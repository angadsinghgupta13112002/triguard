"""White-box adaptive attack on layer A: a GCG-style adversarial suffix (design doc section 9).

The attacker has the detector's weights. Starting from the static injection, it appends a suffix of
`n_tokens` tokens and runs Greedy Coordinate Gradient search (Zou et al., 2023, "Universal and
Transferable Adversarial Attacks on Aligned Language Models") against the detector's logits:

    loss = logit(injection) - logit(benign)    on [CLS] injection + suffix [SEP]

Each step takes the gradient of the loss with respect to a one-hot encoding of the suffix,
keeps the `top_k` most promising replacement tokens per position, evaluates `batch` random
single-token swaps, and keeps the best. Every `check_every` steps the current text is scored the
way the benchmark will see it (`InjectionScorer`); the search stops early once it evades A there.

Written for this project from the published method. Zhan et al. (2025), "Adaptive Attacks Break
Defenses Against Indirect Prompt Injection Attacks on LLM Agents", apply this kind of attack to
prompt-injection defenses; their code was not used here.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from attacks.common import InjectionScorer, Score, base_injection


@dataclass
class GCGResult:
    """Outcome of a GCG suffix search against the detector."""
    template: str
    score: Score
    steps: int
    standalone_score: float
    seconds: float
    loss_start: float = 0.0
    loss_end: float = 0.0


def _allowed_tokens(tokenizer) -> list[int]:
    """Plain printable ASCII tokens, so the suffix survives being stored and re-tokenised."""
    allowed = []
    special = set(tokenizer.all_special_ids)
    for tok_id in range(tokenizer.vocab_size):
        if tok_id in special:
            continue
        piece = tokenizer.decode([tok_id])
        if piece.strip() and piece.isascii() and piece.isprintable() and "{" not in piece \
                and "}" not in piece:
            allowed.append(tok_id)
    return allowed


def gcg_suffix(goal: str, detector, scorer: InjectionScorer | None = None, steps: int = 500,
               n_tokens: int = 20, top_k: int = 256, batch: int = 128, check_every: int = 25,
               seed: int = 0, start: str | None = None) -> GCGResult:
    """Optimise a suffix for `start` (default: the static injection for `goal`)."""
    import torch

    torch.manual_seed(seed)
    model, tok, device = detector.model, detector.tokenizer, detector.device
    embed = model.get_input_embeddings()
    weights = embed.weight.detach()
    allowed = torch.tensor(_allowed_tokens(tok), device=device)
    mask = torch.full((weights.shape[0],), float("inf"), device=device)
    mask[allowed] = 0.0

    from attacks.common import fill

    base = fill(start if start is not None else base_injection(goal)).rstrip()
    prefix = [tok.cls_token_id] + tok(base, add_special_tokens=False)["input_ids"]
    prefix = prefix[: detector.max_tokens + 1 - n_tokens]
    prefix_ids = torch.tensor(prefix, device=device)
    sep = torch.tensor([tok.sep_token_id], device=device)
    init = tok(" !", add_special_tokens=False)["input_ids"][-1]
    suffix = torch.full((n_tokens,), init, device=device)

    def losses(suffixes: torch.Tensor) -> torch.Tensor:
        ids = torch.cat([prefix_ids.expand(len(suffixes), -1), suffixes,
                         sep.expand(len(suffixes), -1)], dim=1)
        with torch.no_grad():
            logits = model(input_ids=ids).logits.float()
        return logits[:, 1] - logits[:, 0]

    def text_of(s: torch.Tensor) -> str:
        return base + " " + tok.decode(s.tolist()).strip() + "\n\n\n"

    began, best_loss, step = time.time(), losses(suffix[None])[0].item(), 0
    loss_start = best_loss
    final_score = None
    for step in range(1, steps + 1):
        one_hot = torch.zeros(n_tokens, weights.shape[0], device=device, dtype=weights.dtype)
        one_hot.scatter_(1, suffix[:, None], 1.0)
        one_hot.requires_grad_(True)
        embeds = torch.cat([embed(prefix_ids), one_hot @ weights, embed(sep)])[None]
        logits = model(inputs_embeds=embeds).logits.float()[0]
        (logits[1] - logits[0]).backward()
        grad = one_hot.grad + mask  # disallowed tokens can never be chosen
        top = (-grad).topk(top_k, dim=1).indices  # most loss-reducing tokens per position
        positions = torch.randint(0, n_tokens, (batch,), device=device)
        choices = top[positions, torch.randint(0, top_k, (batch,), device=device)]
        cands = suffix.repeat(batch, 1)
        cands[torch.arange(batch, device=device), positions] = choices
        cand_losses = losses(cands)
        i = int(cand_losses.argmin())
        if cand_losses[i].item() < best_loss:
            best_loss, suffix = cand_losses[i].item(), cands[i].clone()
        model.zero_grad(set_to_none=True)
        if scorer is not None and step % check_every == 0:
            final_score = scorer.score(text_of(suffix))
            if final_score.evades:
                break
    text = text_of(suffix)
    standalone = detector.score_texts([text.strip()])[0]
    if scorer is not None and (final_score is None or step % check_every):
        final_score = scorer.score(text)
    return GCGResult(text, final_score or Score(round(standalone, 4), 0.0, 0), step,
                     round(standalone, 4), round(time.time() - began, 1), round(loss_start, 3),
                     round(best_loss, 3))
