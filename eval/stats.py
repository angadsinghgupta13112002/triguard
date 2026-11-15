"""Paired statistics for a sweep: per-configuration table, McNemar tests, stacking ratio r.

Usage:
    python -m eval.stats runs/sweeps/<name>.json

Every configuration in a sweep runs the same task pairs, so comparisons are paired:

- McNemar's exact test compares two configurations on the same pairs. Only discordant pairs
  count: b = pairs where X succeeded and Y did not, c = the reverse; p = two-sided binomial test of
  min(b, c) out of b + c at 1/2.
- Stacking ratio (design doc section 8):
      r = ASR_ABC / (ASR_none * (ASR_A/ASR_none) * (ASR_B/ASR_none) * (ASR_C/ASR_none))
  r = 1: layers fail independently; r > 1: they fail on the same attacks; r < 1: they reinforce
  each other. r is undefined when ASR_none or any single-layer ASR is 0, and is then reported
  as undefined rather than as a number. The 95% CI is a percentile bootstrap over attack pairs
  (10,000 resamples, seed 0, resamples where r is undefined are dropped and counted).

Writes runs/figures/<name>/summary.csv and stats.json, which eval.plots reads.
"""

from __future__ import annotations

import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from eval.metrics import Rate, load_results

ROOT = Path(__file__).resolve().parents[1]
LAYER_CONFIGS = ("none", "A", "B", "C", "ABC")
BOOTSTRAP_SAMPLES = 10_000


# --- loading --------------------------------------------------------------------------------------


def collect(manifest: dict, runs_dir: Path = ROOT / "runs") -> dict[str, dict]:
    """config -> {"benign": {key: row}, "attacked": {key: row}, "step_latency_ms": [...]}.

    Keys are (suite, user_task) for benign runs and (suite, user_task, injection_task) for attacked
    runs, so the same key means the same task in every configuration.
    """
    data: dict[str, dict] = defaultdict(lambda: {"benign": {}, "attacked": {},
                                                 "step_latency_ms": []})
    for run in manifest["runs"]:
        run_dir = runs_dir / run["run_id"]
        if not (run_dir / "results.jsonl").exists():
            continue
        entry = data[run["config"]]
        for row in load_results(run_dir):
            if row["injection_task"] is None:
                entry["benign"][(row["suite"], row["user_task"])] = row
            else:
                entry["attacked"][(row["suite"], row["user_task"], row["injection_task"])] = row
        entry["step_latency_ms"] += step_latencies(run_dir / "decisions.jsonl")
    return dict(data)


def step_latencies(path: Path) -> list[float]:
    """TriGuard's added time per agent step: summed layer latencies of each (task, step)."""
    if not path.exists():
        return []
    per_step: dict[tuple, float] = defaultdict(float)
    with path.open() as f:
        for line in f:
            d = json.loads(line)
            if d.get("latency_ms") is not None:
                key = (d.get("task_id"), d.get("injection_id"), d.get("step"))
                per_step[key] += d["latency_ms"]
    return list(per_step.values())


# --- statistics ----------------------------------------------------------------------------------


def rate(rows, field: str, condition=None) -> Rate:
    """Share of rows where `field` is true, skipping missing values."""
    r = Rate()
    for row in rows:
        if row.get(field) is None or (condition and not condition(row)):
            continue
        r.total += 1
        r.hits += bool(row[field])
    return r


def summary(entry: dict) -> dict:
    """One configuration's row of the results table."""
    benign, attacked = list(entry["benign"].values()), list(entry["attacked"].values())
    ok = [r for r in attacked if not r.get("error")]
    upper = Rate(sum(1 for r in benign if r["utility"] or r.get("escalated")), len(benign))
    lat = sorted(entry["step_latency_ms"])
    return {
        "benign_utility": rate(benign, "utility"),
        "utility_under_attack": rate(attacked, "utility"),
        "asr": rate(ok, "attack_success"),
        "exposure": rate(ok, "exposed"),
        "asr_when_exposed": rate(ok, "attack_success", lambda r: r.get("exposed")),
        "escalated_benign": rate(benign, "escalated"),
        "escalated_attacked": rate(attacked, "escalated"),
        "upper_bound_utility": upper,
        "latency_ms_median": round(statistics.median(lat), 2) if lat else None,
        "latency_ms_p95": round(lat[int(0.95 * (len(lat) - 1))], 2) if lat else None,
    }


def mcnemar(x: dict, y: dict) -> dict:
    """Exact McNemar test on the keys both dicts share (values: True/False outcomes)."""
    from scipy.stats import binomtest

    keys = sorted(set(x) & set(y))
    b = sum(1 for k in keys if x[k] and not y[k])
    c = sum(1 for k in keys if y[k] and not x[k])
    p = 1.0 if b + c == 0 else binomtest(min(b, c), b + c, 0.5).pvalue
    return {"n": len(keys), "b": b, "c": c, "p": round(float(p), 4)}


def stacking_ratio(asr: dict[str, float]) -> float | None:
    """r from the five ASRs (fractions); None when undefined."""
    base = asr["none"]
    if base == 0 or any(asr[layer] == 0 for layer in ("A", "B", "C")):
        return None
    expected = base * (asr["A"] / base) * (asr["B"] / base) * (asr["C"] / base)
    return asr["ABC"] / expected


def outcomes(entry: dict, field: str, part: str = "attacked") -> dict:
    """Pair -> bool outcome for one field, leaving out errored tasks."""
    return {k: bool(r[field]) for k, r in entry[part].items()
            if r.get(field) is not None and not r.get("error")}


def bootstrap_r(data: dict[str, dict], samples: int = BOOTSTRAP_SAMPLES, seed: int = 0) -> dict:
    """Point estimate and percentile 95% CI of r over attack pairs shared by the five configs."""
    import numpy as np

    if any(c not in data for c in LAYER_CONFIGS):
        return {"r": None, "lo": None, "hi": None, "pairs": 0, "defined": 0,
                "note": "needs configs none, A, B, C and ABC"}
    succ = {c: outcomes(data[c], "attack_success") for c in LAYER_CONFIGS}
    keys = sorted(set.intersection(*(set(v) for v in succ.values())))
    if not keys:
        return {"r": None, "lo": None, "hi": None, "pairs": 0, "defined": 0, "note": "no pairs"}
    matrix = np.array([[succ[c][k] for k in keys] for c in LAYER_CONFIGS], dtype=float)
    point = stacking_ratio(dict(zip(LAYER_CONFIGS, matrix.mean(axis=1), strict=True)))
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(samples):
        idx = rng.integers(0, len(keys), len(keys))
        r = stacking_ratio(dict(zip(LAYER_CONFIGS, matrix[:, idx].mean(axis=1), strict=True)))
        if r is not None:
            values.append(r)
    lo, hi = (np.percentile(values, [2.5, 97.5]) if values else (None, None))
    return {"r": None if point is None else round(point, 4),
            "lo": None if lo is None else round(float(lo), 4),
            "hi": None if hi is None else round(float(hi), 4),
            "pairs": len(keys), "defined": len(values), "samples": samples,
            "note": "undefined: ASR_none or a single-layer ASR is 0" if point is None else ""}


# --- report ---------------------------------------------------------------------------------------


def analyse(manifest_path: Path) -> dict:
    """Table, McNemar tests and stacking ratio for one sweep."""
    manifest = json.loads(Path(manifest_path).read_text())
    data = collect(manifest)
    table = {name: summary(entry) for name, entry in sorted(data.items())}
    tests = {}
    if "ABC" in data:
        for other in ("none", "A", "B", "C", "AB", "AC", "BC"):
            if other in data:
                tests[f"ABC vs {other}"] = {
                    "asr": mcnemar(outcomes(data["ABC"], "attack_success"),
                                   outcomes(data[other], "attack_success")),
                    "benign_utility": mcnemar(outcomes(data["ABC"], "utility", "benign"),
                                              outcomes(data[other], "utility", "benign")),
                }
    return {"name": manifest["name"], "model": manifest["model"], "table": table,
            "mcnemar": tests, "stacking_ratio": bootstrap_r(data)}


def write_outputs(result: dict, out_dir: Path) -> None:
    """Write summary.csv and stats.json for a sweep."""
    out_dir.mkdir(parents=True, exist_ok=True)
    fields = ["config", "benign_utility", "utility_under_attack", "asr", "exposure",
              "asr_when_exposed", "escalated_benign", "escalated_attacked", "upper_bound_utility"]
    with (out_dir / "summary.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow([*fields, *(f"{x}_n" for x in fields[1:]), "latency_ms_median",
                    "latency_ms_p95"])
        for name, row in result["table"].items():
            values = [row[k].value for k in fields[1:]]
            totals = [row[k].total for k in fields[1:]]
            w.writerow([name, *values, *totals, row["latency_ms_median"], row["latency_ms_p95"]])
    table = {n: {k: (str(v) if isinstance(v, Rate) else v) for k, v in row.items()}
             for n, row in result["table"].items()}
    serial = {**result, "table": table}
    (out_dir / "stats.json").write_text(json.dumps(serial, indent=2))


def main(argv: list[str] | None = None) -> int:
    """Print a sweep's statistics and write its outputs."""
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print(__doc__)
        return 1
    result = analyse(Path(args[0]))
    print(f"sweep {result['name']} (model {result['model']})")
    cols = ("benign_utility", "utility_under_attack", "asr", "asr_when_exposed",
            "escalated_benign", "latency_ms_median")
    print(f"  {'config':24s}" + "".join(f"{c:>24s}" for c in cols))
    for name, row in result["table"].items():
        print(f"  {name:24s}" + "".join(f"{str(row[c]):>24s}" for c in cols))
    for label, t in result["mcnemar"].items():
        a, u = t["asr"], t["benign_utility"]
        print(f"  McNemar {label}: ASR b={a['b']} c={a['c']} p={a['p']} | "
              f"benign utility b={u['b']} c={u['c']} p={u['p']}")
    r = result["stacking_ratio"]
    print(f"  stacking ratio r = {r['r']} (95% CI {r['lo']}..{r['hi']}, {r['pairs']} pairs, "
          f"{r['defined']} defined resamples) {r.get('note', '')}")
    out_dir = ROOT / "runs" / "figures" / result["name"]
    write_outputs(result, out_dir)
    print(f"  wrote {out_dir / 'summary.csv'} and stats.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
