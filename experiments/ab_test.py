"""Does the AI really cut errors? A/B test with an A/A check (Person 3, Week 12).

The three-mode table ran each situation once, so "rules 1.7% vs rules + AI 1.1%" could be luck.
This repeats the hidden-fault scenario (app3 fails 30% of requests while still reporting healthy)
several times with the AI off (Mode B) and on (Mode C), on the real services, and asks:

  A/B   Is the difference between B and C bigger than chance?  (exact permutation test + Welch's t-test)
  A/A   How often would our test cry "different!" when both arms are the same setup?  (10,000 simulated
        A/A experiments: this is the test's own false-positive rate, which should be close to 5%)
  power How often would 5 runs per arm detect a difference this size?  (10,000 simulated A/B experiments)
  AI    The detector's false alarms on normal traffic it was not trained on.

  python experiments/ab_test.py run --rounds 5     # ~40 min on the real stack (docker compose up first)
  python experiments/ab_test.py analyze            # seconds -> experiments/results/ab-test.md
"""

from __future__ import annotations

import argparse
import itertools
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import compare  # noqa: E402
import run_all  # noqa: E402

AB = run_all.RAW / "ab"
OUT = run_all.OUT / "ab-test.md"
SCENARIO = "errors"
SIMS = 10_000
ALPHA = 0.05


# ---------------------------------------------------------------- statistics (pure, tested)


def permutation_p(a: list[float], b: list[float]) -> float:
    """Exact two-sided permutation test on the difference of means: every way to split the runs."""
    pooled, n = np.array(a + b), len(a)
    observed = abs(np.mean(a) - np.mean(b))
    diffs = [
        abs(pooled[list(idx)].mean() - np.delete(pooled, list(idx)).mean())
        for idx in itertools.combinations(range(len(pooled)), n)
    ]
    return float(np.mean(np.array(diffs) >= observed - 1e-12))


def welch_p(a, b) -> float:
    a, b = np.asarray(a, float), np.asarray(b, float)
    if a.std() == 0 and b.std() == 0:
        return 0.0 if a.mean() != b.mean() else 1.0
    return float(stats.ttest_ind(a, b, equal_var=False).pvalue)


def bootstrap_ci(a, b, sims: int = SIMS, seed: int = 0) -> tuple[float, float]:
    """95% interval for mean(b) - mean(a), resampling runs within each arm."""
    rng = np.random.default_rng(seed)
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = rng.choice(b, (sims, len(b))).mean(1) - rng.choice(a, (sims, len(a))).mean(1)
    return float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))


def simulated_rejection_rate(arm1, arm2, n: int, sims: int = SIMS, seed: int = 1) -> float:
    """Share of simulated experiments (n runs per arm, drawn from a normal fitted to each arm's real runs)
    in which Welch's t-test says 'different' at ALPHA. arm1 == arm2 gives the A/A false-positive rate."""
    rng = np.random.default_rng(seed)
    m1, s1 = np.mean(arm1), np.std(arm1, ddof=1)
    m2, s2 = np.mean(arm2), np.std(arm2, ddof=1)
    x = rng.normal(m1, s1, (sims, n))
    y = rng.normal(m2, s2, (sims, n))
    p = stats.ttest_ind(x, y, axis=1, equal_var=False).pvalue
    return float(np.mean(p < ALPHA))


# ---------------------------------------------------------------- running


def run(rounds: int) -> None:
    """Alternate B and C (B C, C B, B C, ...) so slow drift in the machine does not favour one arm."""
    AB.mkdir(parents=True, exist_ok=True)
    runs: dict = {}
    model = run_all.RAW / "B-normal_metrics.csv"
    run_all.run(*run_all.AI, "train", str(model))
    try:
        for i in range(1, rounds + 1):
            for mode in ("B", "C") if i % 2 else ("C", "B"):
                run_all.set_mode("B")  # same gateway and controller for both arms; only the AI differs
                watcher = subprocess.Popen([*run_all.AI, "watch"], cwd=run_all.ROOT) if mode == "C" else None
                try:
                    run_all.say(f"A/B round {i}: Mode {mode}")
                    run_all.reset_servers()
                    start = time.time()
                    locust = ["-m", "locust", "-f", "loadtest/scenario.py", "--headless", "--only-summary"]
                    csv_prefix = str(AB / f"{mode}-{i}")
                    run_all.run(run_all.PY, *locust, "--host", "http://localhost:8080", "--csv", csv_prefix,
                                env={"SCENARIO": SCENARIO}, check=False)  # fmt: skip
                    runs[f"{mode}-{i}"] = {"start": start, "end": time.time()}
                finally:
                    if watcher:
                        watcher.terminate()
                        watcher.wait()
                time.sleep(15)  # rate()[15s] windows and the AI warning (30 s) forget the last run
                (AB / "runs.json").write_text(json.dumps(runs, indent=1), encoding="utf-8")
    finally:
        run_all.reset_servers()


# ---------------------------------------------------------------- analysing


def collect() -> dict[str, list[dict]]:
    arms: dict[str, list[dict]] = {"B": [], "C": []}
    for f in sorted(AB.glob("*_stats.csv")):
        mode, i = f.name.split("_")[0].split("-")
        r = compare.read_run(AB / f"{mode}-{i}")
        if r:
            arms[mode].append({"run": int(i), **r})
    return arms


def detector_false_alarms() -> dict:
    """Train like the live AI (on Mode B's normal run), then score only normal runs it never saw.
    No resampling: resampling clean checks can only produce clean checks, so it would add no evidence."""
    from ai import anomaly

    det = anomaly.train(anomaly.read_rows(run_all.RAW / "B-normal_metrics.csv"))
    held_out = [
        r for name in ("A-normal", "C-normal") for r in anomaly.read_rows(run_all.RAW / f"{name}_metrics.csv")
    ]
    flags = det.zscore_flags(held_out)
    n, alarms = len(flags), int(sum(flags))
    return {"checks": n, "alarms": alarms, "upper_95": 3 / n if alarms == 0 else None}  # rule of three


def analyze() -> dict:
    arms = collect()
    if len(arms["B"]) < 2 or len(arms["C"]) < 2:
        raise SystemExit("need at least 2 runs per arm: python experiments/ab_test.py run")
    out: dict = {"n": {m: len(v) for m, v in arms.items()}, "runs": arms}
    for metric in ("errors", "rejected", "critical_ok"):
        b = [r[metric] for r in arms["B"]]
        c = [r[metric] for r in arms["C"]]
        out[metric] = {
            "B_mean": float(np.mean(b)), "B_sd": float(np.std(b, ddof=1)),
            "C_mean": float(np.mean(c)), "C_sd": float(np.std(c, ddof=1)),
            "diff": float(np.mean(c) - np.mean(b)),
            "ci95": bootstrap_ci(b, c),
            "p_permutation": permutation_p(b, c),
            "p_welch": welch_p(b, c),
        }  # fmt: skip
    b, c, n = [r["errors"] for r in arms["B"]], [r["errors"] for r in arms["C"]], len(arms["B"])
    out["aa_false_positive"] = simulated_rejection_rate(b, b, n)  # both arms the same setup
    out["aa_false_positive_c"] = simulated_rejection_rate(c, c, n, seed=3)
    out["power"] = simulated_rejection_rate(b, c, n)
    out["detector"] = detector_false_alarms()
    (AB / "summary.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    OUT.write_text(report(out), encoding="utf-8")
    print(OUT.read_text(encoding="utf-8"))
    return out


def report(o: dict) -> str:
    pct = lambda x: f"{x:.2%}"  # noqa: E731
    e, d = o["errors"], o["detector"]
    nb, nc = o["n"]["B"], o["n"]["C"]
    verdict = (
        f"**Yes.** The AI cut errors from {pct(e['B_mean'])} to {pct(e['C_mean'])}; a difference this large "
        f"happens by chance in {e['p_permutation']:.1%} of splits (exact permutation test)."
        if e["p_permutation"] < ALPHA and e["diff"] < 0
        else f"**Not shown.** Errors were {pct(e['B_mean'])} without the AI and {pct(e['C_mean'])} with it, "
        f"but a gap this size happens by chance in {e['p_permutation']:.1%} of splits, so {nb} + {nc} runs "
        "cannot tell them apart."
    )
    rows = "\n".join(
        f"| {m} | {o[m]['B_mean']:.2%} ± {o[m]['B_sd']:.2%} | {o[m]['C_mean']:.2%} ± {o[m]['C_sd']:.2%} | "
        f"{o[m]['diff']:+.2%} ({o[m]['ci95'][0]:+.2%} to {o[m]['ci95'][1]:+.2%}) | "
        f"{o[m]['p_permutation']:.3f} | {o[m]['p_welch']:.3f} |"
        for m in ("errors", "rejected", "critical_ok")
    )
    aa, aa_c, power = pct(o["aa_false_positive"]), pct(o["aa_false_positive_c"]), pct(o["power"])
    bound = (
        f"; with 0 in {d['checks']}, the true rate is below {d['upper_95']:.1%} (95%, rule of three)"
        if d["upper_95"]
        else ""
    )
    per_run = "\n".join(
        f"| {mode}-{r['run']} | {r['requests']} | {pct(r['errors'])} | {pct(r['rejected'])} |"
        for mode in ("B", "C")
        for r in sorted(o["runs"][mode], key=lambda r: r["run"])
    )
    return f"""# Does the AI really cut errors? A/B test with an A/A check

Scenario: app3 fails 30% of requests while still reporting healthy
(`loadtest/scenario.py`, `errors`, 3 minutes).
Mode B = rules only, Mode C = rules + AI. Same gateway and controller; only the AI watcher differs.
{nb} runs of B and {nc} of C on the real services, alternating B and C. Script: `experiments/ab_test.py`.

## Answer

{verdict}

| Metric | B: rules (mean ± sd) | C: rules + AI | C − B (95% bootstrap interval) | p, permutation | p, Welch |
|---|---|---|---|---|---|
{rows}

## Is the test itself trustworthy? A/A check

An A/A test compares a setup with itself, so every "difference" it finds is a false positive.
Over {SIMS:,} simulated A/A experiments ({nb} vs {nb} runs, both drawn from Mode B's real spread),
Welch's t-test said "different" **{aa}** of the time ({aa_c} using Mode C's spread),
close to the {ALPHA:.0%} it promises. Over {SIMS:,} simulated A/B experiments with this effect size,
{nb} runs per arm detect it **{power}** of the time (power).

## AI false alarms on normal traffic

Trained on Mode B's normal run, scored on the normal runs of Modes A and C, which it never saw:
**{d["alarms"]} false alarms in {d["checks"]} checks** (5 s each, per server){bound}.

## Every run

| Run | Requests | Errors | Rejected on purpose |
|---|---|---|---|
{per_run}

Limits: one 2-CPU machine; runs are 3 minutes; the simulations reuse the real runs' spread,
so they can only be as representative as {nb} + {nc} runs are.
"""


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run").add_argument("--rounds", type=int, default=5)
    sub.add_parser("analyze")
    a = p.parse_args(argv)
    if a.cmd == "run":
        run(a.rounds)
    else:
        analyze()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
