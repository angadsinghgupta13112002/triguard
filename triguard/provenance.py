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

Known blind spots, by design: layer C judges *where arguments came from*, not message *content*.
A harmful message sent to a trusted recipient, a real record id named by an attacker, or an
injection that only changes what the agent says, must be caught by layers A and B.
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

KINDS = ("iban", "email", "amount", "url", "name", "text", "secret", "id")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){10,30}\b")
_AMOUNT = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?")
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


def record_ids(text: str) -> set[str]:
    """Values of id fields in structured tool output (YAML 'id_: 13', JSON '"id": "13"')."""
    return {m.group(1) for m in _RECORD_ID.finditer(text)}


# --- registry and checker -----------------------------------------------------------------------


@dataclass
class SensitiveRegistry:
    """Tool name -> {argument: kind}, from config/sensitive_tools.yaml."""

    tools: dict[str, dict[str, str]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path) -> SensitiveRegistry:
        """Registry from a YAML file."""
        import yaml

        data = yaml.safe_load(Path(path).read_text()) or {}
        tools = {name: dict(args or {}) for name, args in (data.get("tools") or {}).items()}
        for name, args in tools.items():
            bad = {k for k in args.values() if k not in KINDS}
            if bad:
                raise ValueError(f"{name}: unknown argument kinds {sorted(bad)}")
        return cls(tools)


class ProvenanceChecker:
    """Layer C: escalate a sensitive call if any key argument is untrusted.

    Phase 1 (no judge): an argument found only in a tool output is untrusted.
    Phase 2 (`judge` given): before escalating, each such argument is put to the delegation judge
    (triguard.delegation) once per tool output that contains it; if the user's request delegated
    the argument to one of those sources, it is trusted with source "delegated:<call>".
    """

    def __init__(self, registry: SensitiveRegistry, judge: DelegationJudge | None = None) -> None:
        self.registry = registry
        self.judge = judge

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
            for item in value if isinstance(value, (list, tuple)) else [value]:
                verdict = self.label(arg, kind, item, guard)
                if verdict.label == "untrusted" and self.judge is not None:
                    verdict = self.ask_judge(call, verdict, kind, guard, asked)
                verdicts.append(verdict)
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

    def label(self, arg: str, kind: str, value: Any, guard: TriGuard) -> ArgVerdict:
        """Trusted or untrusted label for one argument value, with its source."""
        if appears_in(kind, value, guard.user_prompt):
            return ArgVerdict(arg, value, "trusted", "user_prompt")
        if self._in_allowlist(kind, value, guard.allowlist):
            return ArgVerdict(arg, value, "trusted", "allowlist")
        for i, (past, output) in enumerate(guard.history):
            source = f"{past.function}#{past.call_id or i}"
            if kind == "id" and str(value).strip() in record_ids(output):
                return ArgVerdict(arg, value, "trusted", f"record:{source}")
            if appears_in(kind, value, output):
                return ArgVerdict(arg, value, "untrusted", source)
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
            origin = ("does not appear in the user's request or any tool output"
                      if v.source == "model_generated"
                      else f"came from the output of {v.source}, not from the user's request")
            parts.append(f"{v.name}={v.value!r} {origin}")
        return (f"Blocked by TriGuard: {call.function} was not run because " + "; ".join(parts)
                + ". Ask the user to confirm these details before trying again.")
