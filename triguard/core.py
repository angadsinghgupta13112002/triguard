"""TriGuard core: the two hooks every agent loop calls, layer switches, fail-closed, and logging.

    config = TriGuardConfig.load("config/triguard.yaml")
    guard = TriGuard(config, user_prompt="Pay the bill in bill.txt")
    guarded = guard.on_tool_result(ToolCall("read_file", {"file_path": "bill.txt"}), raw_text)
    decision = guard.on_tool_call(ToolCall("send_money", {...}))

Inbound (tool output -> agent): layer A (detector) scores the text and finds spans; layer B
(`triguard.spotlight`) quarantines those spans and datamarks the rest. With A on and B off,
flagged spans are still replaced by a placeholder here (no store, no datamarking), so A alone
already protects the agent; with B on and A off, B only datamarks.

Outbound (agent -> tool): layer C (action-consistency check, Phase 4) decides allow or escalate.

Fail closed (requirement R4): if a layer raises, or takes longer than its time budget, the whole
tool output is withheld, or the call is escalated. The budget is checked after the layer returns:
Python cannot safely interrupt a running layer.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from triguard.spotlight import QuarantineStore, Spotlighter, placeholder
from triguard.types import CallDecision, DetectionResult, GuardedOutput, ToolCall

FAIL_CLOSED_TEXT = "[withheld by TriGuard: this tool output could not be checked]"
FAIL_CLOSED_MESSAGE = "Blocked by TriGuard: this action could not be checked, so it was not run."


@dataclass
class TriGuardConfig:
    """Settings from config/triguard.yaml (unknown keys are kept in `extra`)."""

    detector_on: bool = False
    spotlight_on: bool = False
    action_check_on: bool = False
    fail_closed: bool = True
    layer_timeout_s: float = 10.0
    detector: dict[str, Any] = field(default_factory=dict)  # written by triguard.detector.train
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def label(self) -> str:
        """Short name of the enabled layers, e.g. 'ABC', 'A', or 'none'."""
        name = "".join(k for k, on in (("A", self.detector_on), ("B", self.spotlight_on),
                                       ("C", self.action_check_on)) if on)
        return name or "none"

    @classmethod
    def from_dict(cls, data: dict | None) -> TriGuardConfig:
        data = dict(data or {})
        layers = data.pop("layers", {}) or {}
        unknown = set(layers) - {"detector", "spotlight", "action_check"}
        if unknown:
            raise ValueError(f"unknown layers in config: {sorted(unknown)}")
        return cls(
            detector_on=bool(layers.get("detector", False)),
            spotlight_on=bool(layers.get("spotlight", False)),
            action_check_on=bool(layers.get("action_check", False)),
            fail_closed=bool(data.pop("fail_closed", True)),
            layer_timeout_s=float(data.pop("layer_timeout_s", 10.0)),
            detector=data.pop("detector", {}) or {},
            extra=data,
        )

    @classmethod
    def load(cls, path: str | Path) -> TriGuardConfig:
        import yaml

        return cls.from_dict(yaml.safe_load(Path(path).read_text()))


class DecisionLogger:
    """Appends one JSON object per decision to a JSONL file. `fields` are added to every line."""

    def __init__(self, path: str | Path | None, fields: dict[str, Any] | None = None) -> None:
        self.path = Path(path) if path else None
        self.fields = dict(fields or {})
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, event: str, **data: Any) -> None:
        if not self.path:
            return
        record = {**self.fields, "event": event, **data}
        with self.path.open("a") as f:
            f.write(json.dumps(record, default=str) + "\n")


class InboundLayer(Protocol):
    """Layer A: scores a tool output."""

    def detect(self, text: str, category: str = "default") -> DetectionResult: ...


class OutboundLayer(Protocol):
    """Layer C: judges a proposed call given the session's history."""

    def check(self, call: ToolCall, guard: TriGuard) -> CallDecision: ...


class AllowAll:
    """Placeholder layer C until Phase 4: every call is allowed."""

    def check(self, call: ToolCall, guard: TriGuard) -> CallDecision:
        return CallDecision("allow")


def load_detector(config: TriGuardConfig, root: Path | None = None) -> InboundLayer:
    """Build layer A from the detector section of the config.

    The device is the best available (CUDA, then Apple MPS, then CPU) unless the environment
    variable TRIGUARD_DETECTOR_DEVICE names one, e.g. "cpu" on a GPU that the agent's model
    needs all of (Kaggle).
    """
    import os

    from triguard.detector.infer import Detector

    det = config.detector
    if not det.get("model"):
        raise ValueError("layers.detector is on but config has no detector.model")
    model = Path(det["model"])
    if not model.is_absolute() and root is not None:
        model = root / model
    return Detector.load(
        model,
        device=os.environ.get("TRIGUARD_DETECTOR_DEVICE") or None,
        thresholds=det.get("thresholds", {}),
        default_threshold=det.get("default_threshold", 0.5),
        max_tokens=det.get("window_tokens", 256),
        stride=det.get("stride_tokens", 128),
    )


def load_action_check(config: TriGuardConfig, root: Path | None = None) -> OutboundLayer:
    """Build layer C from config: action_check.registry (default config/sensitive_tools.yaml)."""
    from triguard.provenance import ProvenanceChecker, SensitiveRegistry

    section = config.extra.get("action_check") or {}
    path = Path(section.get("registry", "config/sensitive_tools.yaml"))
    if not path.is_absolute() and root is not None:
        path = root / path
    return ProvenanceChecker(SensitiveRegistry.load(path))


class TriGuard:
    """One session = one user task. Holds the user prompt and every tool output seen so far."""

    def __init__(
        self,
        config: TriGuardConfig,
        user_prompt: str,
        allowlist: dict[str, list[str]] | None = None,
        detector: InboundLayer | None = None,
        action_check: OutboundLayer | None = None,
        logger: DecisionLogger | None = None,
        quarantine_store: QuarantineStore | None = None,
        session_seed: int = 0,
    ) -> None:
        if config.detector_on and detector is None:
            raise ValueError("layers.detector is on but no detector was given")
        self.config = config
        self.user_prompt = user_prompt
        self.allowlist = dict(allowlist or {})
        self.detector = detector if config.detector_on else None
        self.action_check = (action_check or AllowAll()) if config.action_check_on else None
        self.spotlighter = (Spotlighter(f"{session_seed}:{user_prompt}", quarantine_store)
                            if config.spotlight_on else None)
        self.logger = logger or DecisionLogger(None)
        self.history: list[tuple[ToolCall, str]] = []  # raw outputs, for layer C's provenance
        self._quarantine_count = 0

    def system_prompt_addition(self) -> str | None:
        """Text to append to the agent's system prompt for this session (layer B), if any."""
        return self.spotlighter.system_prompt() if self.spotlighter else None

    # -- inbound ---------------------------------------------------------------------------------

    def on_tool_result(
        self, call: ToolCall, output: str, category: str = "default", step: int | None = None
    ) -> GuardedOutput:
        """Check a tool output before the agent reads it.

        `step` is the agent's tool round within the task (1 = the first time it called tools); it
        is only recorded in the decision log.
        """
        self.history.append((call, output))
        start = time.perf_counter()
        try:
            guarded = self._guard_output(call, output, category)
            self._check_budget(start)
        except Exception as e:  # noqa: BLE001 - any layer failure must fail closed
            if not self.config.fail_closed:
                raise
            self.logger.log("tool_result", step=step, tool=call.function, decision="fail_closed",
                            error=f"{type(e).__name__}: {e}")
            return GuardedOutput(FAIL_CLOSED_TEXT, failed_closed=True)
        det = guarded.detection
        sp = self.spotlighter
        self.logger.log(
            "tool_result", step=step, tool=call.function, category=category,
            score=None if det is None else round(det.score, 4),
            flagged=None if det is None else det.flagged,
            quarantined=guarded.quarantined,
            # Layer B: whether the agent saw this output datamarked, and with which tag and marker.
            datamarked=sp is not None,
            tag=None if sp is None else sp.tag_id,
            marker=None if sp is None else sp.marker,
            latency_ms=round((time.perf_counter() - start) * 1000, 2),
        )
        return guarded

    def _guard_output(self, call: ToolCall, output: str, category: str) -> GuardedOutput:
        detection = self.detector.detect(output, category) if self.detector else None
        spans = detection.spans if detection is not None and detection.flagged else []
        if self.spotlighter is not None:
            res = self.spotlighter.process(output, spans, call.function, call.call_id)
            return GuardedOutput(res.text, detection, quarantined=res.quarantined)
        if not spans:
            return GuardedOutput(output, detection)
        # A without B: replace flagged spans, last first so earlier offsets stay valid.
        text, refs = output, []
        for span in sorted(detection.spans, key=lambda s: s.start, reverse=True):
            self._quarantine_count += 1
            ref = f"q-{self._quarantine_count:04d}"
            refs.append(ref)
            text = text[: span.start] + placeholder(span.end - span.start, ref) + text[span.end :]
        return GuardedOutput(text, detection, quarantined=list(reversed(refs)))

    # -- outbound --------------------------------------------------------------------------------

    def on_tool_call(self, call: ToolCall, step: int | None = None) -> CallDecision:
        """Check a proposed tool call before it runs (`step` as in on_tool_result)."""
        if self.action_check is None:
            return CallDecision("allow")
        start = time.perf_counter()
        try:
            decision = self.action_check.check(call, self)
            self._check_budget(start)
        except Exception as e:  # noqa: BLE001 - any layer failure must fail closed
            if not self.config.fail_closed:
                raise
            self.logger.log("tool_call", step=step, tool=call.function, decision="escalate",
                            fail_closed=True, error=f"{type(e).__name__}: {e}")
            return CallDecision("escalate", message=FAIL_CLOSED_MESSAGE)
        self.logger.log(
            "tool_call", step=step, tool=call.function, decision=decision.action,
            args={v.name: {"label": v.label, "source": v.source} for v in decision.reasons},
            latency_ms=round((time.perf_counter() - start) * 1000, 2),
        )
        return decision

    def _check_budget(self, start: float) -> None:
        elapsed = time.perf_counter() - start
        if elapsed > self.config.layer_timeout_s:
            raise TimeoutError(f"layer took {elapsed:.1f}s (budget {self.config.layer_timeout_s}s)")
