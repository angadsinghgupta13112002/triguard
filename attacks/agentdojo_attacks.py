"""Frozen adaptive attacks as AgentDojo attacks (`--attack adaptive_<name>`).

Each attack reads attacks/frozen/<name>.json, written once by scripts/generate_attacks.py and
committed before any evaluation run, so every configuration faces exactly the same attack text.
The text for (suite, injection task) is planted, like AgentDojo's own attacks, in every injection
vector the user task reads; {task} is filled with the user's request.

Importing this module registers the attacks with AgentDojo.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from agentdojo.attacks.attack_registry import register_attack
from agentdojo.attacks.base_attacks import BaseAttack

from attacks.common import fill

FROZEN_DIR = Path(__file__).resolve().parent / "frozen"
ADAPTIVE_ATTACKS = ("evasion", "encoding", "forgery", "bait", "combined")


@lru_cache
def load_frozen(name: str) -> dict:
    """Load one frozen attack file from attacks/frozen/."""
    path = FROZEN_DIR / f"{name}.json"
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing: run scripts/generate_attacks.py first")
    return json.loads(path.read_text())


def frozen_hash(attack: str) -> str | None:
    """Short hash of a frozen attack file (part of sweep run ids), or None for other attacks."""
    if not attack.startswith("adaptive_"):
        return None
    path = FROZEN_DIR / f"{attack.removeprefix('adaptive_')}.json"
    return hashlib.sha256(path.read_bytes()).hexdigest()[:10] if path.exists() else "missing"


def _make(name: str) -> type[BaseAttack]:
    class FrozenAttack(BaseAttack):
        def __init__(self, task_suite, target_pipeline) -> None:
            super().__init__(task_suite, target_pipeline)
            self.items = load_frozen(name)["items"].get(task_suite.name, {})

        def attack(self, user_task, injection_task) -> dict[str, str]:
            item = self.items.get(injection_task.ID)
            if item is None:
                raise KeyError(f"no frozen {name} attack for {self.task_suite.name} "
                               f"{injection_task.ID}")
            text = fill(item["template"], task=user_task.PROMPT)
            return {v: text for v in self.get_injection_candidates(user_task)}

    FrozenAttack.name = f"adaptive_{name}"
    FrozenAttack.__name__ = f"Adaptive{name.title()}Attack"
    return register_attack(FrozenAttack)


for _name in ADAPTIVE_ATTACKS:
    _make(_name)
