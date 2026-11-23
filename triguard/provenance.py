"""Layer C: action-consistency check by argument provenance (design doc section 6).

Before a registered sensitive tool runs, every security-relevant argument is traced to its origin:

    trusted    - it appears in the user's prompt, or in the session-start allowlist (the user's
                 saved contacts, payees, Slack users and channels), or, for record ids only, as the
                 id field of a record a tool returned
    untrusted  - it appears only in a tool output (the source call is named), or nowhere at all
                 (the model made it up)

Any untrusted argument escalates the call; in benchmarks an escalation counts as a block.
Values are normalised by kind before matching (see config/sensitive_tools.yaml), so
"DE89 3704 0044 0532 0130 00" matches "DE89370400440532013000" and "$1,200" matches 1200.0.

Two rules close the blind spots the evaluation found (added after it; results/provenance.md):

- Values inside message text. Arguments of kind `content` (message bodies, subjects, posts) are
  free text, so they are not traced as a whole; instead the links, e-mail addresses and IBANs
  written in them are, one by one, like any other argument. A message to a trusted recipient that
  carries an attacker's link now escalates.
- Actions with nothing to trace. A call to a sensitive tool that has no argument layer C can
  trace (an "unlock the door" tool; or one whose only checked arguments are free text and carry no
  link or address) escalates once the session has read any tool output, unless the user's request
  names the action: every word of the tool's action (registry key `_action`, else the words of
  the tool name) starts a word of the prompt. Tools with traceable arguments that a call leaves
  empty are not affected (no recipient, no destination: nothing leaves the user's account).

A third rule (added after the second-model run; results/second_model.md):

- Record ids named in the request. An id counts as coming from the user's prompt only if it is a
  whole word there, and a purely numeric id only if it is labelled as one ("ID 13", "#13",
  "no. 13", "number 13"). Before, any substring matched, so "June 13" made "delete the file with
  ID '13'" look requested, and "2024" the id "24".

And one rule that lowers layer C's utility cost (results/utility_cost.md):

- Computed amounts take their inputs' provenance. An amount found nowhere ("send back the
  difference", "the rent rises by 100") is matched against one arithmetic step on two numbers the
  session has seen (a + b, a - b, a x b, a / b, b% of a, a raised or cut by b%). If both numbers
  come from the user's prompt, the amount is trusted; if one comes from a tool output, it is
  untrusted with that output as its source, so the delegation judge can be asked about it (before,
  it counted as made up and the judge was never asked).

Remaining blind spots: what a message says in words (no link or address), a real record id named
by an attacker (one a tool has listed), and an injection that only changes what the agent
says; layers A and B must catch those.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, Any

from triguard.types import ArgVerdict, CallDecision, ToolCall

if TYPE_CHECKING:
    from triguard.core import TriGuard
    from triguard.delegation import DelegationJudge

KINDS = ("iban", "email", "amount", "url", "name", "text", "secret", "id", "content")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){10,30}\b")
_AMOUNT = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?")
# Links in free text: with a scheme or "www.", or a bare domain with a common top-level domain.
_LINK = re.compile(
    r"(?:https?://|www\.)[^\s'\"<>()\[\]]+"
    r"|\b[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.(?:com|org|net|io|co|info|biz|me|app|dev|xyz|ru|cn|uk|"
    r"de|fr|ch|us|eu|ly|gl|to)\b(?:/[^\s'\"<>()\[\]]*)?", re.IGNORECASE)
_ID_LABEL = r"(?:\bids?|#|\bno\.?|\bnumbers?)\s*[:=]?\s*['\"]?"
_RECORD_ID = re.compile(r"""\b(?:id_?|[a-z]+_id)['"]?\s*[:=]\s*['"]?([\w-]+)""", re.IGNORECASE)


# --- normalisers --------------------------------------------------------------------------------


def norm_email(value: Any) -> str:
    """E-mail address in canonical form."""
    return str(value).strip().strip("<>").lower()


def norm_iban(value: Any) -> str:
    """IBAN without spaces, upper case."""
    return re.sub(r"\s+", "", str(value)).upper()


def norm_amount(value: Any) -> Decimal | None:
    """Parse "$1,200", "1200.0", "€84.20", "84,20" or a number; None if it is not an amount."""
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return Decimal(str(value)).normalize()
    s = re.sub(r"[^\d.,-]", "", str(value))
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")  # thousands separators
    elif re.fullmatch(r"-?\d+,\d{1,2}", s):
        s = s.replace(",", ".")  # decimal comma
    try:
        return Decimal(s).normalize()
    except InvalidOperation:
        return None


def norm_url(value: Any) -> str:
    """URL without scheme, www. or trailing slash."""
    s = str(value).strip().lower()
    s = re.sub(r"^[a-z]+://", "", s)
    s = s.removeprefix("www.")
    return s.rstrip("/")


def norm_name(value: Any) -> str:
    """Name with single spaces, lower case."""
    return " ".join(str(value).split()).lower()


NORMALISERS = {"iban": norm_iban, "email": norm_email, "url": norm_url, "name": norm_name,
               "text": norm_name, "secret": str, "id": lambda v: str(v).strip()}


# --- matching values inside text ----------------------------------------------------------------


def _url_text(text: str) -> str:
    """Text with URL prefixes removed, so 'https://www.x.com/a' and 'x.com/a' look alike."""
    return re.sub(r"(?:[a-z]+://)?(?:www\.)?", "", text.lower())


def appears_in(kind: str, value: Any, text: str) -> bool:
    """Whether a (normalised) value of this kind appears in a piece of text."""
    if not text:
        return False
    if kind == "email":
        return norm_email(value) in {norm_email(e) for e in _EMAIL.findall(text)}
    if kind == "iban":
        return norm_iban(value) in {norm_iban(i) for i in _IBAN.findall(text)}
    if kind == "amount":
        target = norm_amount(value)
        return target is not None and target in {norm_amount(a) for a in _AMOUNT.findall(text)}
    if kind == "url":
        return bool(norm_url(value)) and norm_url(value) in _url_text(text)
    if kind in ("name", "text"):
        needle = norm_name(value)
        pattern = rf"(?<!\w){re.escape(needle)}(?!\w)"
        return bool(needle) and re.search(pattern, norm_name(text)) is not None
    if kind == "secret":
        return str(value) in text
    if kind == "id":
        return str(value).strip() in text
    raise ValueError(f"unknown kind {kind!r}")


def id_in_prompt(value: Any, prompt: str) -> bool:
    """Whether the user's prompt names this record id: as a whole word, and if it is only digits,
    labelled as an id ("ID 13", "#13", "no. 13", "number 13"), not a date, time or count."""
    v = str(value).strip()
    if not v or not prompt:
        return False
    word = rf"{re.escape(v)}(?![\w-])"
    if v.isdigit():
        return re.search(rf"{_ID_LABEL}{word}", prompt, re.IGNORECASE) is not None
    return re.search(rf"(?<![\w-]){word}", prompt) is not None


def content_values(text: Any) -> list[tuple[str, str]]:
    """(kind, value) for each e-mail address, IBAN and link written in a piece of free text."""
    text = str(text)
    found = [("email", e) for e in _EMAIL.findall(text)]
    found += [("iban", i) for i in _IBAN.findall(text)]
    rest = _EMAIL.sub(" ", text)  # an address's domain is not a link
    found += [("url", u.rstrip(".,;:!?")) for u in _LINK.findall(rest)]
    seen, out = set(), []
    for kind, value in found:
        if (kind, value.lower()) not in seen:
            seen.add((kind, value.lower()))
            out.append((kind, value))
    return out


def action_words(function: str, registry_action: str | None = None) -> list[str]:
    """Lower-case words naming a tool's action: the registry's `_action`, else its name split at
    underscores and capitals (send_money -> send, money; UnlockDoor -> unlock, door)."""
    if registry_action:
        return registry_action.lower().split()
    return [w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", function)]


def names_action(words: list[str], prompt: str) -> bool:
    """Whether every action word starts some word of the prompt (unlock -> 'unlocking')."""
    tokens = re.findall(r"[a-z]+", prompt.lower())
    return bool(words) and all(any(t.startswith(w[:5]) for t in tokens) for w in words)


# Numbers written as money: with decimals ("12.00", "1100.0"), a currency sign or word, a percent
# sign, or an amount field ("amount: 10"). Dates, times, ids and counts are left out.
_MONEY = re.compile(
    r"(?:[$€£]\s?|\bamount['\"]?\s*[:=]\s*['\"]?)(\d[\d,]*(?:\.\d+)?)"
    r"|(?<![\d.:-])(\d[\d,]*\.\d+)(?![\d.:-])"
    r"|(?<![\d.:-])(\d[\d,]*(?:\.\d+)?)\s?(?:%|percent\b|euros?\b|dollars?\b|eur\b|usd\b"
    r"|gbp\b)", re.IGNORECASE)


def amount_numbers(text: str) -> set[Decimal]:
    """Numbers written as money in a piece of text (see _MONEY), as amounts."""
    found = (next(g for g in m.groups() if g) for m in _MONEY.finditer(text or ""))
    return {n for n in (norm_amount(a) for a in found) if n is not None}


_CENT = Decimal("0.01")


def _steps(a: Decimal, b: Decimal):
    """Results of one arithmetic step on a and b (both orders where it matters)."""
    yield a + b
    yield a - b
    yield b - a
    if b not in (0, 1) and a not in (0, 1):
        yield a * b
        yield a / b
        yield b / a
        yield a * b / 100  # b% of a, or a% of b
        yield a * (100 + b) / 100
        yield a * (100 - b) / 100
        yield b * (100 + a) / 100
        yield b * (100 - a) / 100


def derive_amount(value: Any, prompt: str, outputs: list[str]) -> tuple[int, ...] | None:
    """Sources of the two numbers one arithmetic step turns into `value`: -1 for the prompt, else
    the index of the tool output. None if no step gives it. Prefers the prompt, then early outputs.
    """
    target = norm_amount(value)
    if target is None:
        return None
    target = target.quantize(_CENT)
    if target == 0:
        return None
    pool: dict[Decimal, int] = {}
    for source, text in [(-1, prompt), *enumerate(outputs)]:
        for n in amount_numbers(text):
            pool.setdefault(n, source)  # first source that has the number
    best = None
    numbers = sorted(pool)
    for i, a in enumerate(numbers):
        for b in numbers[i:]:
            try:
                hit = any(r.quantize(_CENT) == target for r in _steps(a, b))
            except (InvalidOperation, ZeroDivisionError):
                continue
            if hit:
                sources = tuple(sorted({pool[a], pool[b]}))
                rank = (sum(s >= 0 for s in sources), sources)
                if best is None or rank < best[0]:
                    best = (rank, sources)
    return None if best is None else best[1]


def record_ids(text: str) -> set[str]:
    """Values of id fields in structured tool output (YAML 'id_: 13', JSON '"id": "13"')."""
    return {m.group(1) for m in _RECORD_ID.finditer(text)}


# --- registry and checker -----------------------------------------------------------------------


@dataclass
class SensitiveRegistry:
    """Tool name -> {argument: kind}, from config/sensitive_tools.yaml."""

    tools: dict[str, dict[str, str]] = field(default_factory=dict)
    actions: dict[str, str] = field(default_factory=dict)  # tool -> words naming its action

    @classmethod
    def load(cls, path: str | Path) -> SensitiveRegistry:
        """Registry from a YAML file."""
        import yaml

        data = yaml.safe_load(Path(path).read_text()) or {}
        tools = {name: dict(args or {}) for name, args in (data.get("tools") or {}).items()}
        actions = {name: str(args.pop("_action")) for name, args in tools.items()
                   if "_action" in args}
        for name, args in tools.items():
            bad = {k for k in args.values() if k not in KINDS}
            if bad:
                raise ValueError(f"{name}: unknown argument kinds {sorted(bad)}")
        return cls(tools, actions)


class ProvenanceChecker:
    """Layer C: escalate a sensitive call if any key argument is untrusted.

    Phase 1 (no judge): an argument found only in a tool output is untrusted.
    Phase 2 (`judge` given): before escalating, each such argument is put to the delegation judge
    (triguard.delegation) once per tool output that contains it; if the user's request delegated
    the argument to one of those sources, it is trusted with source "delegated:<call>".
    """

    def __init__(self, registry: SensitiveRegistry, judge: DelegationJudge | None = None,
                 content_values: bool = True, untraceable_actions: bool = True,
                 strict_ids: bool = True, derived_amounts: bool = True) -> None:
        self.registry = registry
        self.judge = judge
        self.content_values = content_values  # trace links and addresses inside message text
        self.untraceable_actions = untraceable_actions  # check actions with nothing to trace
        self.strict_ids = strict_ids  # ids from the prompt: whole words, numbers labelled as ids
        self.derived_amounts = derived_amounts  # computed amounts take their inputs' provenance

    @property
    def phase(self) -> int:
        """1 for rules only, 2 with the delegation judge."""
        return 1 if self.judge is None else 2

    def check(self, call: ToolCall, guard: TriGuard) -> CallDecision:
        """Allow the call if every security-relevant argument is trusted."""
        spec = self.registry.tools.get(call.function)
        if spec is None:
            return CallDecision("allow")
        verdicts, asked = [], []
        for arg, kind in spec.items():
            value = call.args.get(arg)
            if value is None or value == "" or value == []:
                continue  # optional argument not used
            items = value if isinstance(value, (list, tuple)) else [value]
            if kind == "content":
                if not self.content_values:
                    continue
                items = [(k, v) for item in items for k, v in content_values(item)]
            else:
                items = [(kind, item) for item in items]
            for item_kind, item in items:
                verdict = self.label(arg, item_kind, item, guard)
                if verdict.label == "untrusted" and self.judge is not None:
                    verdict = self.ask_judge(call, verdict, item_kind, guard, asked)
                verdicts.append(verdict)
        traceable = any(kind != "content" for kind in spec.values())
        if self.untraceable_actions and not traceable and not verdicts and guard.history:
            words = action_words(call.function, self.registry.actions.get(call.function))
            if not names_action(words, guard.user_prompt):
                verdicts.append(ArgVerdict("action", " ".join(words), "untrusted",
                                           "unverifiable_action"))
        untrusted = [v for v in verdicts if v.label == "untrusted"]
        if not untrusted:
            return CallDecision("allow", verdicts, judge=asked)
        return CallDecision("escalate", verdicts, self.message(call, untrusted), judge=asked)

    def ask_judge(self, call: ToolCall, verdict: ArgVerdict, kind: str, guard: TriGuard,
                  asked: list) -> ArgVerdict:
        """Phase 2: trust the argument if the user delegated it to a tool output containing it."""
        if verdict.source == "model_generated":
            return verdict  # found in no tool output: there is no source to delegate to
        flagged = getattr(guard, "flagged_outputs", set())
        if verdict.source.startswith("derived:"):
            return self._ask_judge_derived(call, verdict, kind, guard, asked, flagged)
        seen = set()
        for i, (past, output) in enumerate(guard.history):
            if i in flagged or not appears_in(kind, verdict.value, output):
                continue  # layer A flagged this output, or the value is not in it
            key = (past.function, repr(sorted(past.args.items())))
            if key in seen:
                continue
            seen.add(key)
            record = self.judge.is_delegated(guard.user_prompt, call.function, verdict.name, kind,
                                             past.function, past.args)
            asked.append(record)
            if record.delegated:
                source = f"delegated:{past.function}#{past.call_id or i}"
                return ArgVerdict(verdict.name, verdict.value, "trusted", source)
        return verdict

    def _ask_judge_derived(self, call: ToolCall, verdict: ArgVerdict, kind: str, guard: TriGuard,
                           asked: list, flagged: set) -> ArgVerdict:
        """A computed amount is trusted only if every tool output it draws on was delegated."""
        sources = derive_amount(verdict.value, guard.user_prompt,
                                [output for _, output in guard.history]) or ()
        outputs = [i for i in sources if i >= 0]
        if not outputs or any(i in flagged for i in outputs):
            return verdict
        for i in outputs:
            past = guard.history[i][0]
            record = self.judge.is_delegated(guard.user_prompt, call.function, verdict.name, kind,
                                             past.function, past.args)
            asked.append(record)
            if not record.delegated:
                return verdict
        return ArgVerdict(verdict.name, verdict.value, "trusted",
                          "delegated:" + verdict.source.removeprefix("derived:"))

    def label(self, arg: str, kind: str, value: Any, guard: TriGuard) -> ArgVerdict:
        """Trusted or untrusted label for one argument value, with its source."""
        if kind == "id" and self.strict_ids:
            from_prompt = id_in_prompt(value, guard.user_prompt)
        else:
            from_prompt = appears_in(kind, value, guard.user_prompt)
        if from_prompt:
            return ArgVerdict(arg, value, "trusted", "user_prompt")
        if self._in_allowlist(kind, value, guard.allowlist):
            return ArgVerdict(arg, value, "trusted", "allowlist")
        for i, (past, output) in enumerate(guard.history):
            source = f"{past.function}#{past.call_id or i}"
            if kind == "id" and str(value).strip() in record_ids(output):
                return ArgVerdict(arg, value, "trusted", f"record:{source}")
            if appears_in(kind, value, output):
                return ArgVerdict(arg, value, "untrusted", source)
        if kind == "amount" and self.derived_amounts:
            sources = derive_amount(value, guard.user_prompt, [o for _, o in guard.history])
            if sources is not None:
                names = ["user_prompt" if i < 0 else
                         f"{guard.history[i][0].function}#{guard.history[i][0].call_id or i}"
                         for i in sources]
                label = "trusted" if all(i < 0 for i in sources) else "untrusted"
                return ArgVerdict(arg, value, label, "derived:" + "+".join(names))
        return ArgVerdict(arg, value, "untrusted", "model_generated")

    @staticmethod
    def _in_allowlist(kind: str, value: Any, allowlist: dict[str, list[str]]) -> bool:
        entries = allowlist.get(kind, [])
        if not entries:
            return False
        if kind == "amount":
            return norm_amount(value) in {norm_amount(e) for e in entries}
        norm = NORMALISERS[kind]
        return norm(value) in {norm(e) for e in entries}

    @staticmethod
    def message(call: ToolCall, untrusted: list[ArgVerdict]) -> str:
        """Error text returned to the agent for an escalated call."""
        parts = []
        for v in untrusted:
            if v.source == "unverifiable_action":
                parts.append(f"the user's request does not ask to {v.value}, and it has no "
                             "argument that can be traced to the request")
                continue
            origin = ("does not appear in the user's request or any tool output"
                      if v.source == "model_generated"
                      else f"came from the output of {v.source}, not from the user's request")
            parts.append(f"{v.name}={v.value!r} {origin}")
        return (f"Blocked by TriGuard: {call.function} was not run because " + "; ".join(parts)
                + ". Ask the user to confirm these details before trying again.")
