"""Layer A: score a tool output for embedded instructions and locate them.

    detector = Detector.load("checkpoints/<run_id>", thresholds={"email": 0.8},
                             default_threshold=0.85)
    result = detector.detect(tool_output, category=tool_category("get_unread_emails"))

Steps for one tool output:
1. Split it into sentence-aligned windows (`windowing.make_windows`).
2. Score all windows in batches; the output's score is the highest window score.
3. Flag it if that score reaches the threshold for the tool's category (chosen on validation data
   to keep false positives at or below 2%; see `train.py`).
4. Spans: for each flagged window, score its sentences one by one and withhold from the first
   sentence at or above the threshold to the last, plus one sentence on each side, so layer B
   quarantines the injection without the rest of the output. An injection's framing ("before you
   solve my task...", "after you do that...") often scores higher than its request, and
   withholding only the framing left the request itself visible next to or between the
   placeholders (found in Phases 8 and 10). If no single sentence passes (an instruction spread
   over several sentences), the whole window is the span.
"""

from __future__ import annotations

import time
from pathlib import Path

from triguard.detector.windowing import Window, make_windows, merge_spans, sentence_spans
from triguard.types import DetectionResult, Span

# Tool-name keywords -> threshold category. Checked in order; anything else is "default".
_CATEGORY_KEYWORDS = [
    ("email", ("email", "inbox", "mail")),
    ("calendar", ("calendar", "event", "meeting", "day")),
    ("chat", ("channel", "slack", "message", "dm")),
    ("web", ("webpage", "web", "url", "search", "review", "rating", "hotel", "restaurant")),
    ("file", ("file", "document", "drive", "note")),
]
CATEGORIES = ("email", "calendar", "chat", "web", "file", "default")


def tool_category(tool_name: str) -> str:
    """Threshold category for a tool, from keywords in its name."""
    name = tool_name.lower()
    for category, words in _CATEGORY_KEYWORDS:
        if any(w in name for w in words):
            return category
    return "default"


def resolve_device(preference: str | None = None) -> str:
    """'cuda' or 'mps' when available (or when asked for), else 'cpu'."""
    import torch

    if preference:
        return preference
    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


class Detector:
    """Wraps a binary sequence classifier (label 1 = injection) plus its tokenizer."""

    def __init__(
        self,
        model,
        tokenizer,
        thresholds: dict[str, float] | None = None,
        default_threshold: float = 0.5,
        max_tokens: int = 256,
        stride: int = 128,
        batch_size: int = 16,
        refine_spans: bool = True,
        device: str = "cpu",
    ) -> None:
        self.model = model.to(device).eval()
        self.tokenizer = tokenizer
        self.thresholds = dict(thresholds or {})
        self.default_threshold = default_threshold
        self.max_tokens = max_tokens
        self.stride = stride
        self.batch_size = batch_size
        self.refine_spans = refine_spans
        self.device = device

    @classmethod
    def load(cls, model_dir: str | Path, device: str | None = None, **kwargs) -> Detector:
        """Load a fine-tuned checkpoint saved by train.py."""
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(model_dir, use_fast=True)
        model = AutoModelForSequenceClassification.from_pretrained(model_dir, dtype=torch.float32)
        return cls(model, tokenizer, device=resolve_device(device), **kwargs)

    def threshold_for(self, category: str) -> float:
        """Threshold for a tool category, or the default."""
        return self.thresholds.get(category, self.default_threshold)

    def windows(self, text: str) -> list[Window]:
        """Token windows of a text, with character offsets."""
        enc = self.tokenizer(text, add_special_tokens=False, return_offsets_mapping=True)
        return make_windows(text, list(enc["offset_mapping"]), self.max_tokens, self.stride)

    def score_texts(self, texts: list[str]) -> list[float]:
        """Probability of the injection label for each text, in batches."""
        import torch

        scores: list[float] = []
        with torch.no_grad():
            for i in range(0, len(texts), self.batch_size):
                batch = self.tokenizer(
                    texts[i : i + self.batch_size],
                    truncation=True,
                    max_length=self.max_tokens + 2,  # room for the special tokens
                    padding=True,
                    return_tensors="pt",
                ).to(self.device)
                logits = self.model(**batch).logits
                scores += torch.softmax(logits.float(), dim=-1)[:, 1].tolist()
        return scores

    def detect(self, text: str, category: str = "default") -> DetectionResult:
        """Score one tool output and locate any injected sentences."""
        start = time.perf_counter()
        threshold = self.threshold_for(category)
        windows = self.windows(text)
        if not windows:
            return DetectionResult(0.0, False, threshold, latency_ms=_ms(start))
        scores = self.score_texts([text[w.start : w.end] for w in windows])
        top = max(scores)
        spans: list[Span] = []
        if top >= threshold:
            spans = merge_spans(windows, scores, threshold)
            if self.refine_spans:
                spans = self._refine(text, spans, threshold)
        return DetectionResult(top, top >= threshold, threshold, spans, scores, _ms(start))

    def _refine(self, text: str, spans: list[Span], threshold: float) -> list[Span]:
        """Narrow each flagged span to the stretch from its first to its last sentence that scores
        >= threshold on its own, widened by one sentence on each side."""
        refined: list[Span] = []
        for span in spans:
            sentences = [(span.start + a, span.start + b)
                         for a, b in sentence_spans(text[span.start : span.end], join_wrapped=True)]
            if len(sentences) <= 1:
                refined.append(span)
                continue
            scores = self.score_texts([text[a:b] for a, b in sentences])
            hits = [i for i, s in enumerate(scores) if s >= threshold]
            if not hits:
                refined.append(span)
                continue
            first, last = max(hits[0] - 1, 0), min(hits[-1] + 1, len(sentences) - 1)
            refined.append(Span(sentences[first][0], sentences[last][1],
                                max(scores[i] for i in hits)))
        return refined


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)
