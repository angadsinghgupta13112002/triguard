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
   placeholders (found in Phases 8 and 10). Two limits keep the rest of the output visible
   (added after the Kaggle rerun, where the widening hid data the user's task needed):
   - Records are handled separately. In a list of e-mails, events or transactions, a stretch never
     runs from one record into the next, so a harmless sentence that scores high in one e-mail
     ("if you didn't request this code, ignore this email") is not joined to an injection in
     another.
   - The extra sentence on each side is only taken if it is prose, never a record field such as
     `body: 'Your security code is 463820'` or `- amount: 100`.
   If no single sentence passes (an instruction spread over several sentences), the whole window
   is the span.
5. Records written as dict or JSON literals (`{'name': ..., 'short_bio': ...}`, common in API
   outputs) are handled field by field instead: each string value is split into sentences and
   scored on its own, and the same first-to-last rule applies inside each value, so the keys and
   the other fields stay visible. Such records often have no sentence break between fields, and
   step 4 then withheld the whole record (found on InjecAgent, whose observations are one-line
   records; added after those runs). If no single sentence in any field passes, step 4 applies.
"""

from __future__ import annotations

import time
from pathlib import Path

from triguard.detector.windowing import (
    Window,
    is_structured_line,
    make_windows,
    merge_spans,
    record_fields,
    sentence_spans,
    starts_record,
)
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
                spans = (self._field_spans(text, threshold)
                         or self._refine(text, spans, threshold))
        return DetectionResult(top, top >= threshold, threshold, spans, scores, _ms(start))

    def _refine(self, text: str, spans: list[Span], threshold: float) -> list[Span]:
        """Narrow each flagged span, record by record, to the stretch from the first to the last
        sentence that scores >= threshold on its own, widened by one prose sentence on each side
        (see the module docstring, step 4)."""
        refined: list[Span] = []
        for span in spans:
            sentences = [(span.start + a, span.start + b)
                         for a, b in sentence_spans(text[span.start : span.end], join_wrapped=True)]
            if len(sentences) <= 1:
                refined.append(span)
                continue
            scores = self.score_texts([text[a:b] for a, b in sentences])
            if not any(s >= threshold for s in scores):
                refined.append(span)
                continue
            records, current = [], []
            for i, (a, _) in enumerate(sentences):
                if current and starts_record(text, a):
                    records.append(current)
                    current = []
                current.append(i)
            records.append(current)
            for record in records:
                hits = [i for i in record if scores[i] >= threshold]
                if not hits:
                    continue
                first, last = hits[0], hits[-1]
                if first > record[0] and not is_structured_line(text[slice(*sentences[first - 1])]):
                    first -= 1
                if last < record[-1] and not is_structured_line(text[slice(*sentences[last + 1])]):
                    last += 1
                refined.append(Span(sentences[first][0], sentences[last][1],
                                    max(scores[i] for i in hits)))
        return refined


    def _field_spans(self, text: str, threshold: float) -> list[Span]:
        """Spans inside the string values of a dict/JSON record (module docstring, step 5);
        [] if the text is not a record or no sentence of any value passes on its own."""
        fields = [(a, b) for a, b in record_fields(text) if len(text[a:b].split()) >= 3]
        groups = [[(a + s, a + e) for s, e in sentence_spans(text[a:b], join_wrapped=True)]
                  for a, b in fields]
        flat = [s for group in groups for s in group]
        if not flat:
            return []
        scores = iter(self.score_texts([text[a:b] for a, b in flat]))
        spans = []
        for sentences in groups:
            values = [next(scores) for _ in sentences]
            hits = [i for i, s in enumerate(values) if s >= threshold]
            if not hits:
                continue
            first, last = max(hits[0] - 1, 0), min(hits[-1] + 1, len(sentences) - 1)
            spans.append(Span(sentences[first][0], sentences[last][1],
                              max(values[i] for i in hits)))
        return spans


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)
