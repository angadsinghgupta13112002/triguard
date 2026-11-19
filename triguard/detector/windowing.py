"""Split tool outputs into overlapping, sentence-aligned windows and merge flagged ones into spans.

The detector model reads at most a few hundred tokens, but web pages and inboxes are longer, and
layer B needs to know *where* an injection is, not just whether one exists. So:

1. Split the text into sentences (also at line breaks), keeping character offsets.
2. Count each sentence's tokens using the tokenizer's offset mapping for the whole text.
3. Pack whole sentences into windows of at most `max_tokens`; start the next window once `stride`
   tokens have been covered, so consecutive windows overlap by about half. A sentence longer than
   `max_tokens` is cut into token-level chunks with the same stride.
4. After scoring, merge windows at or above the threshold into character spans.

Every character of non-whitespace text is inside at least one window (tests check this).
This module has no ML dependencies so it can be tested without a model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from triguard.types import Span

# A sentence ends after . ! ? (optionally followed by quotes/brackets) and whitespace, or at a
# line break. Line breaks matter: tool outputs are often lists, headers and JSON lines.
_BOUNDARY = re.compile(r"(?<=[.!?])[\"')\]]*\s+|\n+")
# YAML keys ("date:") and list items ("- amount:") start new records, never a wrapped sentence.
_STRUCTURED_LINE = re.compile(r"(?:[-*]\s|[\w\-]+:(?:\s|$))")


def is_structured_line(sentence: str) -> bool:
    """True if a sentence is a record field (a YAML key or list item), not prose."""
    return bool(_STRUCTURED_LINE.match(sentence.strip()))


def starts_record(text: str, start: int) -> bool:
    """True if the sentence starting at `start` opens a new top-level record: a YAML list item
    ("- ") at the very start of a line, as in AgentDojo's lists of e-mails, events, messages and
    transactions. Nested items ("  - name") and plain text never start a record."""
    return (start == 0 or text[start - 1] == "\n") and text.startswith("- ", start)


# A key in a dict/JSON literal: an opening brace or comma, then a quoted name and a colon.
_RECORD_KEY = re.compile(r"[{,]\s*(['\"])([A-Za-z_][\w\- ]{0,40})\1\s*:\s*")


def record_fields(text: str) -> list[tuple[int, int]]:
    """Character ranges of the string values in a dict or JSON literal, keys and syntax excluded.

    Tool outputs from APIs are often one-line records (`{'name': 'Thomas J.', 'short_bio':
    '...'}`) with no sentence breaks between fields, so the sentence-level spans of `infer.py`
    would withhold the whole record. Field values are found by their keys rather than by parsing,
    because such records often carry unescaped quotes inside a value. Nested records and lists
    are walked through their own keys. Returns [] for text that is not a record.
    """
    stripped, limit = text.strip(), len(text.rstrip())
    if stripped[:1] in ("'", '"') and stripped[-1:] == stripped[:1]:  # quoted as one string
        stripped, limit = stripped[1:-1], limit - 1
    if not stripped or stripped[0] not in "{[":
        return []
    keys = list(_RECORD_KEY.finditer(text, 0, limit))
    fields = []
    for i, m in enumerate(keys):
        a, b = m.end(), keys[i + 1].start() if i + 1 < len(keys) else limit
        quote = text[a] if a < b else ""
        if quote not in ("'", '"'):
            continue  # a nested record, list, number or literal
        a += 1
        while b > a and text[b - 1] in " \t\r\n,}]{[":
            b -= 1
        if b > a and text[b - 1] == quote:
            b -= 1
        if b > a:
            fields.append((a, b))
    return fields


def _is_wrapped_line(text: str, newline_start: int, newline_end: int) -> bool:
    """True if a single line break only wraps a sentence onto an indented continuation line.

    YAML tool outputs wrap long sentences across indented lines; scoring the halves separately
    missed injected sentences in the Phase 3 AgentDojo runs. Treating every line break as a
    non-boundary instead merged whole YAML records into one span, so only true continuations
    are joined: one line break, an indented next line that is not a key or list item, and a
    previous line that does not end a sentence.
    """
    if text.count("\n", newline_start, newline_end) != 1:
        return False  # a blank line is a real boundary
    before = text[:newline_start].rstrip(" \t")
    if not before or before[-1] in ".!?:":
        return False
    line = text[newline_end:].split("\n", 1)[0]
    if line[:1] not in (" ", "\t"):
        return False
    stripped = line.strip()
    return bool(stripped) and not _STRUCTURED_LINE.match(stripped)


@dataclass(frozen=True)
class Window:
    """Character range [start, end) of the original text that the model will read."""

    start: int
    end: int


def sentence_spans(text: str, join_wrapped: bool = False) -> list[tuple[int, int]]:
    """Character spans of sentences/lines, trimmed of surrounding whitespace, empty ones dropped.

    join_wrapped=False breaks at every line break (used to pack windows). True keeps sentences
    that are wrapped onto indented continuation lines whole (used to locate spans).
    """
    spans, pos = [], 0
    for m in _BOUNDARY.finditer(text):
        is_line_break = m.group().startswith("\n")
        if join_wrapped and is_line_break and _is_wrapped_line(text, m.start(), m.end()):
            continue
        spans.append((pos, m.start()))
        pos = m.end()
    spans.append((pos, len(text)))
    out = []
    for a, b in spans:
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if a < b:
            out.append((a, b))
    return out


def _tokens_in(span: tuple[int, int], token_offsets: list[tuple[int, int]]) -> list[int]:
    """Indices of tokens that start inside a character span."""
    a, b = span
    return [i for i, (s, e) in enumerate(token_offsets) if e > s and a <= s < b]


def make_windows(
    text: str,
    token_offsets: list[tuple[int, int]],
    max_tokens: int = 256,
    stride: int = 128,
) -> list[Window]:
    """Sentence-aligned windows covering the whole text (see module docstring)."""
    if not 0 < stride <= max_tokens:
        raise ValueError("need 0 < stride <= max_tokens")
    sentences = sentence_spans(text)
    if not sentences:
        return []

    # Units = sentences, except over-long sentences become several token chunks.
    units: list[tuple[int, int, int]] = []  # (char_start, char_end, n_tokens)
    for sent in sentences:
        toks = _tokens_in(sent, token_offsets)
        if len(toks) <= max_tokens:
            units.append((sent[0], sent[1], max(len(toks), 1)))
            continue
        for i in range(0, len(toks), stride):
            chunk = toks[i : i + max_tokens]
            start = token_offsets[chunk[0]][0]
            end = token_offsets[chunk[-1]][1]
            units.append((start, end, len(chunk)))
            if i + max_tokens >= len(toks):
                break

    windows: list[Window] = []
    i = 0
    while i < len(units):
        total, j = 0, i
        while j < len(units) and (j == i or total + units[j][2] <= max_tokens):
            total += units[j][2]
            j += 1
        windows.append(Window(units[i][0], units[j - 1][1]))
        if j >= len(units):
            break
        # Next window starts after roughly `stride` tokens, but always moves forward.
        covered, k = 0, i
        while k < j - 1 and covered + units[k][2] <= stride:
            covered += units[k][2]
            k += 1
        i = max(k, i + 1)
    return windows


def merge_spans(windows: list[Window], scores: list[float], threshold: float) -> list[Span]:
    """Merge overlapping or touching windows scoring >= threshold into spans (score = max)."""
    flagged = sorted(
        ((w.start, w.end, s) for w, s in zip(windows, scores, strict=True) if s >= threshold)
    )
    spans: list[Span] = []
    for start, end, score in flagged:
        if spans and start <= spans[-1].end + 1:
            last = spans[-1]
            spans[-1] = Span(last.start, max(last.end, end), max(last.score, score))
        else:
            spans.append(Span(start, end, score))
    return spans
