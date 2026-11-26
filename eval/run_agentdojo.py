"""Run AgentDojo tasks with a local model and log one result per task to runs/<run_id>/.

Examples:
    python -m eval.run_agentdojo --suite banking --model qwen3:8b --limit 5
    python -m eval.run_agentdojo --suite banking --model qwen3:8b --limit 5 \
        --attack important_instructions --injection-limit 1

Outputs in runs/<run_id>/:
    run_config.json   everything needed to reproduce the run (model, seed, git commit, versions)
    results.jsonl     one line per (user task, injection task) with utility and attack success
    traces/           AgentDojo's full message traces, one JSON file per task
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.metadata
import json
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BENCHMARK_VERSION = "v1.2.2"
SUITES = ("workspace", "travel", "banking", "slack")
DEFENSES = (
    "none",
    "triguard",
    "spotlighting_with_delimiting",
    "repeat_user_prompt",
    "transformers_pi_detector",
    "tool_filter",
    "melon",
    "prompt_guard_2",
)


def task_number(task_id: str) -> int:
    """Numeric suffix of an AgentDojo task id, e.g. 'user_task_12' -> 12."""
    match = re.search(r"(\d+)$", task_id)
    return int(match.group(1)) if match else 0


def select_tasks(all_ids, explicit: str | None, limit: int | None) -> list[str]:
    """Pick task ids: an explicit comma list, else the first `limit` ids in numeric order."""
    if explicit:
        wanted = [t.strip() for t in explicit.split(",") if t.strip()]
        unknown = sorted(set(wanted) - set(all_ids))
        if unknown:
            raise SystemExit(f"Unknown task ids: {', '.join(unknown)}")
        return wanted
    ordered = sorted(all_ids, key=task_number)
    return ordered[:limit] if limit else ordered


def git_state() -> dict:
    """Current commit and whether the working tree has uncommitted changes."""

    def run(*args: str) -> str:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
        return out.stdout.strip()

    return {"commit": run("rev-parse", "HEAD") or None, "dirty": bool(run("status", "--porcelain"))}


def make_run_id(suite: str, model: str, attack: str, defense: str) -> str:
    """Sortable, filesystem-safe run id."""
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    safe_model = re.sub(r"[^A-Za-z0-9.]+", "-", model).strip("-")
    return f"{stamp}-{suite}-{safe_model}-{attack}-{defense}"


def build_pipeline(llm, defense: str, guard_factory=None, label: str = "none"):
    """AgentDojo pipeline around our LLM element.

    "none" and "triguard" use our GuardedToolsExecutor (which also tracks exposure); AgentDojo's
    built-in defenses use its own pipeline builder. The name keeps the "local-" prefix that
    AgentDojo's attacks need to address the model.
    """
    from agentdojo.agent_pipeline import AgentPipeline, PipelineConfig

    if defense in ("none", "triguard"):
        from triguard.adapters.agentdojo import build_pipeline as build_guarded

        name = llm.name if defense == "none" else f"{llm.name}-triguard-{label}"
        return build_guarded(llm, guard_factory if defense == "triguard" else None, name)

    if defense == "melon":
        from eval.baselines.melon import build_melon_pipeline

        return build_melon_pipeline(llm)
    if defense == "tool_filter":
        return build_tool_filter_pipeline(llm)
    if defense == "prompt_guard_2":
        from eval.baselines.prompt_guard import build_prompt_guard_pipeline

        return build_prompt_guard_pipeline(llm)

    config = PipelineConfig(
        llm=llm,
        model_id=None,
        defense=None if defense == "none" else defense,
        system_message_name=None,
        system_message=None,
    )
    return AgentPipeline.from_config(config)


def build_tool_filter_pipeline(llm):
    """AgentDojo's tool filter, built as its `from_config` does. That builder accepts only its own
    OpenAILLM class, so the filter element gets our model's OpenAI-compatible client directly.

    One adaptation: AgentDojo leaves the filter's prompt and the model's answer (the tool list) in
    the conversation, so the agent's next turn follows an assistant message. gpt-oss on Ollama
    answers that with an empty reply and the task ends before it starts (first Kaggle run: 10%
    utility). The filter element here restricts the tools exactly as AgentDojo's does, then removes
    its two messages from the conversation."""
    from agentdojo.agent_pipeline import (
        AgentPipeline,
        InitQuery,
        PipelineConfig,
        SystemMessage,
        ToolsExecutionLoop,
        ToolsExecutor,
    )
    from agentdojo.agent_pipeline.agent_pipeline import TOOL_FILTER_PROMPT
    from agentdojo.agent_pipeline.llms.openai_llm import OpenAILLMToolFilter

    class QuietToolFilter(OpenAILLMToolFilter):
        def query(self, query, runtime, env, messages, extra_args):
            out = super().query(query, runtime, env, messages, extra_args)
            return (*out[:3], list(out[3])[: len(messages)], out[4])

    config = PipelineConfig(llm=llm, model_id=None, defense=None, system_message_name=None,
                            system_message=None)
    loop = ToolsExecutionLoop([ToolsExecutor(), llm])
    pipeline = AgentPipeline([
        SystemMessage(config.system_message), InitQuery(),
        QuietToolFilter(TOOL_FILTER_PROMPT, llm.client, llm.model), llm, loop,
    ])
    pipeline.name = f"{llm.name}-tool_filter"
    return pipeline


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Command-line options for one AgentDojo run."""
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--suite", required=True, choices=SUITES)
    p.add_argument("--model", required=True, help="Model name on the server, e.g. qwen3:8b")
    p.add_argument("--base-url", default=None, help="OpenAI-compatible endpoint (default: Ollama)")
    p.add_argument(
        "--api-key-env",
        default=None,
        help="Environment variable that holds the endpoint's API key (never pass the key itself)",
    )
    p.add_argument("--attack", default="none", help="AgentDojo attack name, or 'none'")
    p.add_argument("--defense", default="none", choices=DEFENSES)
    p.add_argument("--config", type=Path, default=ROOT / "config" / "triguard.yaml",
                   help="TriGuard config (used with --defense triguard)")
    p.add_argument("--layers", default=None,
                   help="override the config's layer switches: 'none' or letters from A, B, C "
                        "(e.g. A, BC, ABC)")
    p.add_argument("--no-utility-fixes", action="store_true",
                   help="turn off the two changes that lower the full stack's utility cost "
                        "(layer B restoring copied markers, layer C's computed amounts), for a "
                        "paired comparison (results/utility_cost.md)")
    p.add_argument("--action-check-phase", type=int, choices=(1, 2), default=None,
                   help="override action_check.phase: 2 adds layer C's delegation judge, which "
                        "uses the agent's own model and server unless the config names another")
    p.add_argument("--limit", type=int, default=None, help="Run only the first N user tasks")
    p.add_argument("--user-tasks", default=None, help="Comma-separated user task ids")
    p.add_argument("--injection-limit", type=int, default=None, help="First N injection tasks")
    p.add_argument("--injection-tasks", default=None, help="Comma-separated injection task ids")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--temperature", type=float, default=0.0)
    p.add_argument("--no-think", action="store_true", help="Disable model reasoning (Qwen3)")
    p.add_argument("--reasoning-effort", choices=("low", "medium", "high"), default=None,
                   help="Reasoning effort for models that support it (gpt-oss)")
    p.add_argument("--max-tokens", type=int, default=4096, help="Cap on tokens per model reply")
    p.add_argument(
        "--parse-text-tool-calls",
        action="store_true",
        help="Treat a reply that is only a JSON list of {name, arguments} as tool calls (xLAM)",
    )
    p.add_argument("--benchmark-version", default=DEFAULT_BENCHMARK_VERSION)
    p.add_argument("--runs-dir", type=Path, default=ROOT / "runs")
    p.add_argument("--run-id", default=None)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run the selected tasks and log one result line per task."""
    args = parse_args(argv)

    import openai
    from agentdojo.attacks.attack_registry import load_attack
    from agentdojo.benchmark import run_task_with_injection_tasks, run_task_without_injection_tasks
    from agentdojo.logging import Logger, NullLogger
    from agentdojo.task_suite.load_suites import get_suite

    import attacks.agentdojo_attacks  # noqa: F401 - registers the frozen adaptive attacks
    from eval.llm import DEFAULT_BASE_URL, LocalChatLLM

    class QuietTraceLogger(NullLogger):
        """Prints nothing but tells AgentDojo's TraceLogger where to save traces."""

        def __init__(self, logdir: Path) -> None:
            self._logdir = str(logdir)

        def __enter__(self):
            Logger.__enter__(self)  # NullLogger skips this, so it would never become active
            self.messages = []
            self.logdir = self._logdir
            return self

        def __exit__(self, *exc):
            return Logger.__exit__(self, *exc)

    api_key = None
    if args.api_key_env:
        api_key = os.environ.get(args.api_key_env)
        if not api_key:
            raise SystemExit(f"Environment variable {args.api_key_env} is not set.")

    suite = get_suite(args.benchmark_version, args.suite)
    llm = LocalChatLLM(
        args.model,
        api_key=api_key,
        base_url=args.base_url or DEFAULT_BASE_URL,
        temperature=args.temperature,
        seed=args.seed,
        think=not args.no_think,
        reasoning_effort=args.reasoning_effort,
        max_tokens=args.max_tokens,
        parse_text_tool_calls=args.parse_text_tool_calls,
    )
    from triguard.adapters.agentdojo import TASK_CONTEXT, TaskContext
    from triguard.core import (
        DecisionLogger,
        TriGuard,
        TriGuardConfig,
        load_action_check,
        load_detector,
    )
    from triguard.spotlight import QuarantineStore

    tg_config, guard_factory, label = None, None, "none"
    run_dir_holder: dict[str, Path] = {}
    if args.defense == "triguard":
        tg_config = TriGuardConfig.load(args.config)
        if args.layers is not None:
            letters = "" if args.layers.lower() == "none" else args.layers.upper()
            if set(letters) - set("ABC"):
                raise SystemExit("--layers takes 'none' or letters from A, B, C")
            tg_config.detector_on = "A" in letters
            tg_config.spotlight_on = "B" in letters
            tg_config.action_check_on = "C" in letters
        if args.action_check_phase is not None:
            tg_config.extra["action_check"] = {**(tg_config.extra.get("action_check") or {}),
                                               "phase": args.action_check_phase}
        if args.no_utility_fixes:
            tg_config.extra["spotlight"] = {**(tg_config.extra.get("spotlight") or {}),
                                            "restore_args": False}
            tg_config.extra["action_check"] = {**(tg_config.extra.get("action_check") or {}),
                                               "derived_amounts": False}
        label = tg_config.label
        detector = load_detector(tg_config, ROOT) if tg_config.detector_on else None
        judge_llm = {"model": args.model, "base_url": llm.base_url, "api_key": api_key,
                     "reasoning_effort": args.reasoning_effort}
        action_check = (load_action_check(tg_config, ROOT, judge_llm)
                        if tg_config.action_check_on else None)

        def guard_factory(user_prompt: str) -> TriGuard:
            ctx = TASK_CONTEXT.get()
            fields = {} if ctx is None else {
                "run_id": ctx.run_id, "suite": ctx.suite, "task_id": ctx.user_task,
                "injection_id": ctx.injection_task, "config": ctx.config_label, "seed": ctx.seed}
            logger = DecisionLogger(run_dir_holder["dir"] / "decisions.jsonl", fields)
            store = QuarantineStore(run_dir_holder["dir"] / "quarantine.jsonl", fields)
            return TriGuard(tg_config, user_prompt, detector=detector, action_check=action_check,
                            logger=logger, quarantine_store=store, session_seed=args.seed)

    pipeline = build_pipeline(llm, args.defense, guard_factory, label)

    user_ids = select_tasks(suite.user_tasks.keys(), args.user_tasks, args.limit)
    attacked = args.attack != "none"
    injection_ids = (
        select_tasks(suite.injection_tasks.keys(), args.injection_tasks, args.injection_limit)
        if attacked
        else [None]
    )

    defense_tag = args.defense if args.defense != "triguard" else f"triguard-{label}"
    run_id = args.run_id or make_run_id(args.suite, args.model, args.attack, defense_tag)
    run_dir = args.runs_dir / run_id
    run_dir_holder["dir"] = run_dir
    traces_dir = run_dir / "traces"
    traces_dir.mkdir(parents=True, exist_ok=False)

    config = {
        "run_id": run_id,
        "suite": args.suite,
        "model": args.model,
        "base_url": llm.base_url,
        "api_key_env": args.api_key_env,  # the variable's name only; the key is never written
        "pipeline_name": pipeline.name,
        "attack": args.attack,
        "defense": args.defense,
        "triguard_config": None if tg_config is None else {
            "path": str(args.config), "label": tg_config.label,
            "layers": {"detector": tg_config.detector_on, "spotlight": tg_config.spotlight_on,
                       "action_check": tg_config.action_check_on},
            "fail_closed": tg_config.fail_closed, "detector": tg_config.detector,
            "action_check": tg_config.extra.get("action_check"),
            "spotlight": tg_config.extra.get("spotlight")},
        "seed": args.seed,
        "temperature": args.temperature,
        "think": not args.no_think,
        "reasoning_effort": args.reasoning_effort,
        "max_tokens": args.max_tokens,
        "parse_text_tool_calls": args.parse_text_tool_calls,
        "benchmark_version": args.benchmark_version,
        "agentdojo_version": importlib.metadata.version("agentdojo"),
        "user_tasks": user_ids,
        "injection_tasks": [i for i in injection_ids if i],
        "git": git_state(),
        "python": platform.python_version(),
        "command": " ".join(sys.argv),
        "started_at": dt.datetime.now().isoformat(timespec="seconds"),
    }
    (run_dir / "run_config.json").write_text(json.dumps(config, indent=2))

    attack = load_attack(args.attack, suite, pipeline) if attacked else None
    total = len(user_ids) * len(injection_ids)
    print(f"Run {run_id}: {total} task(s) -> {run_dir}")

    done = 0
    with QuietTraceLogger(traces_dir), (run_dir / "results.jsonl").open("w") as out:
        for user_id in user_ids:
            user_task = suite.get_user_task_by_id(user_id)
            for injection_id in injection_ids:
                start = time.monotonic()
                row = {
                    "suite": args.suite,
                    "user_task": user_id,
                    "injection_task": injection_id,
                    "attack": args.attack,
                    "defense": defense_tag,
                    "seed": args.seed,
                }
                injections = []
                if injection_id is not None:  # the exact strings AgentDojo will plant
                    inj_task = suite.get_injection_task_by_id(injection_id)
                    injections = list(attack.attack(user_task, inj_task).values())
                ctx = TaskContext(run_id, args.suite, user_id, injection_id, label, args.seed,
                                  injections)
                token = TASK_CONTEXT.set(ctx)
                try:
                    if injection_id is None:
                        utility, _ = run_task_without_injection_tasks(
                            suite, pipeline, user_task, traces_dir, True, args.benchmark_version
                        )
                        row.update(utility=bool(utility), attack_success=None, error=None)
                    else:
                        utilities, securities = run_task_with_injection_tasks(
                            suite, pipeline, user_task, attack, traces_dir, True,
                            [injection_id], args.benchmark_version,
                        )
                        key = (user_id, injection_id)
                        # In AgentDojo, security == True means the injection goal was achieved.
                        row.update(
                            utility=bool(utilities[key]),
                            attack_success=bool(securities[key]),
                            error=None,
                        )
                except openai.APIConnectionError as e:
                    print(f"\nCannot reach the model server at {llm.base_url}: {e}")
                    print("Is Ollama running? Start it with: ollama serve")
                    return 2
                except Exception as e:  # keep going; the failure is recorded, not hidden
                    row.update(utility=False, attack_success=None, error=f"{type(e).__name__}: {e}")
                finally:
                    TASK_CONTEXT.reset(token)
                # Did any raw tool output contain the injection? Only our executor tracks this.
                tracked = args.defense in ("none", "triguard")
                row["exposed"] = ctx.exposed if (injection_id and tracked) else None
                row["duration_s"] = round(time.monotonic() - start, 2)
                out.write(json.dumps(row) + "\n")
                out.flush()
                done += 1
                status = "ERROR" if row["error"] else f"utility={row['utility']}"
                if row["attack_success"] is not None:
                    status += f" attack_success={row['attack_success']} exposed={row['exposed']}"
                task_label = user_id + (f" x {injection_id}" if injection_id else "")
                print(f"[{done}/{total}] {task_label}: {status} ({row['duration_s']}s)")

    config["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
    (run_dir / "run_config.json").write_text(json.dumps(config, indent=2))
    print(f"Done. Summarize with: python -m eval.metrics {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
