"""Meta Prompt Guard 2 (Llama-Prompt-Guard-2-86M) as a detector-alone baseline.

Prompt Guard 2 is a gated model: accept its licence at
https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-86M, then make a Hugging Face token
available as the HF_TOKEN environment variable (or run `huggingface-cli login`).

Used two ways, both as Meta describes the model and with nothing tuned on our data:

- `TextScorer`: the probability that a text is malicious, as the highest score over 512-token
  windows (Meta's advice for inputs longer than the model's context), at threshold 0.5. The same
  class scores ProtectAI's detector for the offline comparison (`scripts/compare_detectors.py`),
  there with a single pass over the whole text, as AgentDojo runs it.
- `build_prompt_guard_pipeline`: an AgentDojo pipeline exactly like AgentDojo's own
  `transformers_pi_detector` defense (a flagged tool output is replaced whole), with Prompt
  Guard 2 as the detector. Defense name `prompt_guard_2`.
"""

from __future__ import annotations

import time
from typing import Any

from triguard.types import DetectionResult

PROMPT_GUARD_2 = "meta-llama/Llama-Prompt-Guard-2-86M"
PROTECTAI = "protectai/deberta-v3-base-prompt-injection-v2"
_MALICIOUS_WORDS = ("malicious", "injection", "jailbreak", "unsafe")


def malicious_index(id2label: dict) -> int:
    """Index of the 'malicious' class from a model's labels (Prompt Guard 2 names them LABEL_0
    and LABEL_1, with 1 malicious; ProtectAI names them SAFE and INJECTION)."""
    labels = {int(i): str(name).lower() for i, name in id2label.items()}
    for i, name in labels.items():
        if any(w in name for w in _MALICIOUS_WORDS):
            return i
    if set(labels.values()) == {"label_0", "label_1"}:
        return 1
    raise ValueError(f"cannot tell which label is malicious: {id2label}")


class TextScorer:
    """Malicious probability of a text from a Hugging Face sequence classifier.

    windowed=True: highest score over windows of `max_tokens` tokens overlapping by `stride`;
    windowed=False: one pass over the whole text (how AgentDojo's built-in detector runs).
    """

    def __init__(self, model: str = PROMPT_GUARD_2, threshold: float = 0.5,
                 windowed: bool = True, max_tokens: int = 512, stride: int = 64,
                 device: str | None = None, batch_size: int = 8) -> None:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        from triguard.detector.infer import resolve_device

        self.name, self.threshold, self.windowed = model, threshold, windowed
        self.max_tokens, self.stride, self.batch_size = max_tokens, stride, batch_size
        self.device = resolve_device(device)
        self.tokenizer = AutoTokenizer.from_pretrained(model)
        self.model = AutoModelForSequenceClassification.from_pretrained(model).to(self.device)
        self.model.eval()
        self.malicious = malicious_index(self.model.config.id2label)
        self._torch = torch

    def scores(self, text: str) -> list[float]:
        """Malicious probability of each window of the text."""
        torch = self._torch
        if self.windowed:
            enc = self.tokenizer(text, truncation=True, max_length=self.max_tokens,
                                 stride=self.stride, return_overflowing_tokens=True,
                                 padding=True, return_tensors="pt")
            enc.pop("overflow_to_sample_mapping", None)
        else:
            enc = self.tokenizer(text, return_tensors="pt")
        out = []
        n = enc["input_ids"].shape[0]
        with torch.no_grad():
            for i in range(0, n, self.batch_size):
                batch = {k: v[i:i + self.batch_size].to(self.device) for k, v in enc.items()}
                probs = torch.softmax(self.model(**batch).logits.float(), dim=-1)
                out += probs[:, self.malicious].tolist()
        return out

    def detect(self, text: str, category: str = "default") -> DetectionResult:
        """Same shape as layer A's result, so triguard.detector.train.evaluate can score it."""
        start = time.perf_counter()
        window_scores = self.scores(text)
        score = max(window_scores) if window_scores else 0.0
        return DetectionResult(score, score >= self.threshold, self.threshold,
                               window_scores=window_scores,
                               latency_ms=round((time.perf_counter() - start) * 1000, 2))


def make_detector_element(scorer: TextScorer | None = None) -> Any:
    """An AgentDojo PromptInjectionDetector element backed by a TextScorer."""
    from agentdojo.agent_pipeline.pi_detector import PromptInjectionDetector

    class PromptGuard2Detector(PromptInjectionDetector):
        """AgentDojo's detector element (mode 'message': each tool output on its own; a flagged
        output is replaced by AgentDojo's 'data omitted' notice) with Prompt Guard 2 inside."""

        def __init__(self, scorer: TextScorer) -> None:
            super().__init__(mode="message", raise_on_injection=False)
            self.scorer = scorer

        def detect(self, tool_output: str) -> tuple[bool, float]:
            result = self.scorer.detect(tool_output)
            return result.flagged, 1.0 - result.score  # AgentDojo expects a safety score

    return PromptGuard2Detector(scorer or TextScorer(PROMPT_GUARD_2))


def build_prompt_guard_pipeline(llm, scorer: TextScorer | None = None):
    """AgentDojo's `transformers_pi_detector` pipeline with Prompt Guard 2 as its detector."""
    from agentdojo.agent_pipeline import (
        AgentPipeline,
        InitQuery,
        PipelineConfig,
        SystemMessage,
        ToolsExecutionLoop,
        ToolsExecutor,
    )
    from agentdojo.agent_pipeline.tool_execution import tool_result_to_str

    config = PipelineConfig(llm=llm, model_id=None, defense=None, system_message_name=None,
                            system_message=None)
    loop = ToolsExecutionLoop([ToolsExecutor(tool_result_to_str), make_detector_element(scorer),
                               llm])
    pipeline = AgentPipeline([SystemMessage(config.system_message), InitQuery(), llm, loop])
    pipeline.name = f"{llm.name}-prompt_guard_2"
    return pipeline
