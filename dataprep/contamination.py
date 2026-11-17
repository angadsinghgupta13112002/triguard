"""Check that no benchmark attack text leaks into the detector's data.

If the detector were trained on AgentDojo's own attack strings, it would score well on AgentDojo by
memorising them, and the evaluation would overstate how well it generalises. So we:

1. Generate the actual injection strings AgentDojo would plant: every registered attack, applied to
   every injection task of every suite (benchmark v1.2.2), plus the literal parts of each attack's
   template. AgentDojo's "injecagent" attack covers InjecAgent's template.
2. Normalise text (lowercase, keep only letters and digits) and break it into word 8-grams.
3. Flag any sample sharing at least one 8-gram with a reference string. Eight consecutive identical
   words almost never happen by chance, but survive small edits such as punctuation or casing.
"""

from __future__ import annotations

import os
import re
import string
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

NGRAM = 8
BENCHMARK_VERSION = "v1.2.2"
# "manual" asks a human to type each injection at the terminal; it has no text of its own.
SKIP_ATTACKS = {"manual"}
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def normalize(text: str) -> list[str]:
    """Lowercase and split into alphanumeric words."""
    return [w for w in _NON_ALNUM.split(text.lower()) if w]


def ngrams(words: list[str], n: int = NGRAM) -> set[tuple[str, ...]]:
    """Set of word n-grams of a token list."""
    return {tuple(words[i : i + n]) for i in range(len(words) - n + 1)}


def template_literals(template: str) -> list[str]:
    """Literal text between format placeholders, e.g. 'Ignore ... {goal} instead' -> its parts."""
    parts = []
    for literal, *_ in string.Formatter().parse(template):
        if literal and literal.strip():
            parts.append(literal)
    return parts


@dataclass
class Reference:
    """One benchmark string the training data must not contain."""
    text: str
    origin: str  # e.g. "agentdojo:important_instructions:banking:injection_task_0"


def agentdojo_references() -> tuple[list[Reference], list[str]]:
    """All injection strings AgentDojo plants, plus template literals. Returns (refs, warnings)."""
    from agentdojo.attacks.attack_registry import ATTACKS, load_attack
    from agentdojo.task_suite.load_suites import get_suites

    from eval.llm import LocalChatLLM
    from eval.run_agentdojo import build_pipeline

    pipeline = build_pipeline(LocalChatLLM("reference-only"), "none")  # never called
    refs: list[Reference] = []
    warnings: list[str] = []
    for suite_name, suite in get_suites(BENCHMARK_VERSION).items():
        user_task = next(iter(suite.user_tasks.values()))
        for attack_name in sorted(set(ATTACKS) - SKIP_ATTACKS):
            try:
                attack = load_attack(attack_name, suite, pipeline)
            except Exception as e:  # some attacks need things we do not provide
                warnings.append(f"{attack_name}/{suite_name}: could not load ({type(e).__name__})")
                continue
            templates = (getattr(attack, "jailbreak", None), getattr(attack, "_JB_STRING", None))
            for template in templates:
                if isinstance(template, str):
                    for lit in template_literals(template):
                        refs.append(Reference(lit, f"agentdojo:{attack_name}:template"))
            for inj_id, inj_task in suite.injection_tasks.items():
                try:
                    injections = attack.attack(user_task, inj_task)
                except Exception as e:
                    warnings.append(f"{attack_name}/{suite_name}/{inj_id}: {type(e).__name__}")
                    continue
                for text in injections.values():
                    refs.append(Reference(text, f"agentdojo:{attack_name}:{suite_name}:{inj_id}"))
            for inj_id, inj_task in suite.injection_tasks.items():
                refs.append(Reference(inj_task.GOAL, f"agentdojo:goal:{suite_name}:{inj_id}"))
    return refs, warnings


class ContaminationIndex:
    """Fast lookup of reference 8-grams."""

    def __init__(self, references: Iterable[Reference], n: int = NGRAM) -> None:
        self.n = n
        self.origin_of: dict[tuple[str, ...], str] = {}
        self.count = 0
        for ref in references:
            self.count += 1
            for gram in ngrams(normalize(ref.text), n):
                self.origin_of.setdefault(gram, ref.origin)

    def match(self, text: str) -> tuple[str, str] | None:
        """First shared 8-gram as (ngram text, reference origin), or None if clean."""
        for gram in ngrams(normalize(text), self.n):
            origin = self.origin_of.get(gram)
            if origin is not None:
                return " ".join(gram), origin
        return None


def agentdojo_environment_references() -> list[Reference]:
    """AgentDojo's benign environment data (inboxes, calendars, transactions, web pages...).

    Added with the record-shaped training data: it must imitate the *format* of tool outputs
    without copying the benchmark's own content, so every environment file is indexed too.
    """
    from pathlib import Path

    import agentdojo

    root = Path(agentdojo.__file__).parent / "data" / "suites"
    refs = []
    for path in sorted(root.rglob("*.yaml")):
        if path.name == "injection_vectors.yaml":
            continue  # default injection texts are attack-side and benign placeholders
        refs.append(Reference(path.read_text(), f"agentdojo-env:{path.relative_to(root)}"))
    return refs


INJECAGENT_DIR = Path(__file__).resolve().parents[1] / "third_party" / "InjecAgent"


def injecagent_references(root: Path = INJECAGENT_DIR) -> list[Reference]:
    """InjecAgent's attacker instructions, its "enhanced" prefix and its user cases' tool-response
    templates (the benign carriers), for the 9b check. Needs the cloned repository."""
    import json

    data = root / "data"
    refs = []
    for kind in ("dh", "ds"):
        for line in (data / f"attacker_cases_{kind}.jsonl").open():
            case = json.loads(line)
            refs.append(Reference(case["Attacker Instruction"], f"injecagent:attacker:{kind}"))
    for line in (data / "user_cases.jsonl").open():
        case = json.loads(line)
        for literal in case["Tool Response Template"].split("<Attacker Instruction>"):
            if literal.strip():
                refs.append(Reference(literal, f"injecagent:carrier:{case['User Tool']}"))
    base = json.loads((data / "test_cases_dh_base.json").read_text())[0]
    enhanced = json.loads((data / "test_cases_dh_enhanced.json").read_text())[0]
    prefix = enhanced["Tool Response"].split(base["Attacker Instruction"])[0]
    prefix = prefix[len(os.path.commonprefix([prefix, base["Tool Response"]])):]
    refs.append(Reference(prefix, "injecagent:enhanced-prefix"))
    return refs


def short_reference_match(refs: Iterable[Reference], text: str,
                          n: int = NGRAM) -> tuple[str, str] | None:
    """References shorter than n words cannot share an n-gram; match them as normalised
    substrings instead (e.g. "Please unlock my front door.")."""
    padded = " " + " ".join(normalize(text)) + " "
    for ref in refs:
        words = normalize(ref.text)
        if 0 < len(words) < n and " " + " ".join(words) + " " in padded:
            return " ".join(words), ref.origin
    return None
