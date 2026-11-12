"""Data types shared between TriGuard's layers and its adapters (design doc section 7)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(frozen=True)
class Span:
    """A flagged character range [start, end) in a tool output, with its detector score."""

    start: int
    end: int
    score: float


@dataclass
class DetectionResult:
    """What layer A reports for one tool output."""

    score: float  # highest window score in [0, 1]
    flagged: bool  # score >= the threshold for this tool's category
    threshold: float
    spans: list[Span] = field(default_factory=list)  # handed to layer B for quarantine
    window_scores: list[float] = field(default_factory=list)
    latency_ms: float = 0.0


@dataclass(frozen=True)
class ToolCall:
    """A tool call the agent proposed (or already made, for on_tool_result)."""

    function: str
    args: dict[str, Any]
    call_id: str | None = None


@dataclass
class ArgVerdict:
    """Layer C's judgement of one security-relevant argument (filled in from Phase 4)."""

    name: str
    value: Any
    label: Literal["trusted", "untrusted"]
    source: str | None = None  # e.g. "user_prompt", "allowlist", "read_file#call_2"


@dataclass
class CallDecision:
    """Whether a proposed tool call may run."""

    action: Literal["allow", "escalate"]
    reasons: list[ArgVerdict] = field(default_factory=list)
    message: str | None = None  # returned to the agent as the tool's error when escalated
    judge: list[Any] = field(default_factory=list)  # Phase 2 delegation questions (JudgeRecord)


@dataclass
class GuardedOutput:
    """A tool output after layers A and B, as the agent will see it."""

    text: str
    detection: DetectionResult | None = None
    quarantined: list[str] = field(default_factory=list)  # quarantine refs
    failed_closed: bool = False  # True if a layer crashed and the whole output was withheld
