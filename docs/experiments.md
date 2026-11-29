# Self-Healing Platform: 3-Mode Experiment Results (Person 3, Week 11–12)

We ran the same traffic and the same failures **three times**, changing only the protection level. Results page:
`experiments/results/report.html` (open in a browser). Table: `experiments/results/three-mode.md`.

To rerun: `docker compose up -d --build` → `python experiments/run_all.py` (about 25 minutes).

## 1. The three modes

| Mode | Controller | Gateway | AI |
|---|---|---|---|
| **A: No protection** | Off (no restarts) | Rate limit and concurrency limit off (`AIMD_DECREASE_FACTOR=1`) | None |
| **B: Rules** | On (detect → remove → restart → return at 10·25·50·100%) | Default settings (50/s, 30 per server, AIMD) | None |
| **C: Rules + AI** | Same as B | Same as B | Warns the Controller when it sees a sick server (repeats every 30 s) |

## 2. Five situations (3 minutes each, 20 users; spike only goes 10 → 150 users)

`normal`, `spike` (scenario 1), `kill` (app2 dies at 60 s, scenario 2), `errors` (app3 returns 30% errors from 60–120 s
while still reporting "healthy"), `slow` (app3 +800 ms, scenario 5). Load: `loadtest/scenario.py`, failures: `chaos/chaos.py`.

## 3. Results (2026-11-29, after the two Gateway fixes in section 5; Mode A's normal/spike/errors/slow runs are from 2026-11-23, where the fixes change nothing; real services, 2-CPU test machine)

| Situation | Metric | A No protection | B Rules | C Rules + AI |
|---|---|---|---|---|
| app2 dies | Errors users saw | 0.0% | 0.0% | 0.0% |
| | Critical request success | 100% | 100% | 100% |
| | Full recovery (MTTR) | never (no Controller: runs on 2 servers) | 14.3 s | 14.2 s |
| app3 30% errors | Errors users saw | 3.5% | 1.7% | **1.1%** |
| | Deliberately rejected (429) | 0% | 3.3% | 2.0% |
| | Critical request success | 95.2% | 96.9% | **97.8%** |
| Traffic spike | p99 response time | 2200 ms | 740 ms | 780 ms |
| | Deliberately rejected (429) | 0% | 50.4% | 50.1% |
| | Requests handled | 6,602 | 10,199 | 10,194 |
| app3 slows down | p99 response time | 1100 ms | 1100 ms | 1100 ms |

Across the three failures combined, errors users saw: **A 1.2% → B 0.6% → C 0.4%**; critical requests that worked: 98.4% → 99.0% → 99.3%.

AI on its own (scored on Mode B logs, where the AI takes no action):

| Failure | Time for AI to notice | Controller health check | False alarms |
|---|---|---|---|
| app3 30% errors | 21 s | never noticed | 0 |
| app3 slows down | 16 s (10 s on 2026-11-23) | never noticed | 0 |
| app2 dies | – (traffic stops, so no numbers to judge) | 1.2 s | 0 |

## 4. What we learned

1. **The rules bring dead servers back.** The Controller notices within about 1 second and restores full service within 15
   seconds. Without it the Gateway's failover keeps users from seeing errors, but the platform runs on two servers until a
   person turns the third back on.
2. **Only the AI sees "alive but sick" servers.** Even while returning 30% errors, `/health` is OK, so the Controller never
   finds out. The AI notices in 21 seconds, and the warned Controller cuts traffic, bringing errors from 1.7% → 1.1%.
3. **During a spike, the Gateway limits protect everything else.** By quickly rejecting about half with 429, p99 drops from 2.2 s → 0.74–0.78 s,
   more requests get handled, and not a single critical request is blocked.
4. **Slow servers still have room for improvement.** The AI notices in 10–16 seconds, but traffic is only cut to 50%, so the
   slowest 1% (p99) stays the same.

## 5. Found, fixed, measured (Gateway, 2026-11-29)

The first run (2026-11-23/24) showed two problems in the Gateway. We fixed both and ran the experiment again.

| Problem found | Fix (`gateway/gateway.py`) | Before → after |
|---|---|---|
| **AIMD punished healthy servers.** One shared concurrency limit was halved on every failed response, so one sick server (app3, 30% errors) made the Gateway turn away requests that app1 and app2 could have served. | Each server gets its own limit (30). A failure halves only that server's limit; when one server is full the request goes to the next one, and `429` comes only when every server is full. | Turned away during the quiet failure: **B 9.2% → 3.3%, C 6.9% → 2.0%**. Errors: B 2.2% → 1.7%, C 1.8% → 1.1%. Spike p99 (B): 1400 → 740 ms |
| **Failover did not fail over.** The weighted pool hands out one server many times in a row (app1 ×100, then app2 ×100, ...). When app2 died during its turn, the retry picked app2 again and gave up with `503`. | Retry every other enabled server once, in order. Found while checking the rerun: Mode B's crash run showed 0.5% errors that the first run did not. | Crash with no protection: **errors 6.6% → 0.0%**, critical requests 93.8% → 100% |

Because failover now works in every mode, Mode A also improved: the headline moved from **3.3% → 0.6%** (first run) to
**1.2% → 0.4%** (now). The gap between modes is smaller, but every number is lower. Tests: `gateway/test_limits.py`
and `gateway/test_gateway.py` (now run in CI) cover both fixes.

## 6. Does the AI really cut errors? A/B test with an A/A check (2026-11-29)

The table above runs each situation once, so "rules 1.7% vs rules + AI 1.1%" could be luck. We repeated the hidden
fault (app3 fails 30% while still reporting healthy) **5 times with the AI off (B) and 5 times with it on (C)** on the
real services, alternating B and C, with a fresh gateway for every run (`experiments/ab_test.py`, full table:
[`results/ab-test.md`](../experiments/results/ab-test.md)).

| | B: rules | C: rules + AI | Difference |
|---|---|---|---|
| Errors users saw (mean ± sd of 5 runs) | 1.93% ± 0.18% | **1.02% ± 0.12%** | **−0.91 points (−47%)**, 95% interval −1.08 to −0.73 |
| Critical requests that worked | 96.7% | **98.6%** | +1.95 points |

- **A/B:** every C run had fewer errors than every B run. Exact permutation test p = 0.008 (the smallest possible with
  5 + 5 runs); Welch's t-test p < 0.001. **The AI's error reduction is confirmed.**
- **A/A check:** over 10,000 simulated A/A experiments (5 vs 5 runs of the same setup, drawn from the real spread),
  Welch's t-test said "different" 4.2% of the time (4.8% with Mode C's spread), close to the 5% it promises, so the
  A/B result is not an artefact of the test. 5 runs per arm detect an effect this size 100% of the time.
- **AI false alarms:** trained on Mode B's normal run, it raised 0 false alarms in 202 checks of normal runs it never
  saw (true rate below 1.5%, 95%).
- In these runs nothing was rejected on purpose (0%), because every run started with a fresh gateway; in the
  three-mode table the errors scenario follows the spike and crash runs, whose AIMD state carries over.

## 7. For teammates

- **Person 2 (Gateway):** both findings above are fixed. Still open: the weighted pool sends long runs to one server
  instead of interleaving them (smooth weighted round robin would spread them).
- **Person 1 (Controller):** 50% on warning isn't enough for "slow servers" (p99 unchanged). Consider cutting further
  based on the warning `score`. The AI now resends warnings every 30 seconds (matching `warn_duration_s`).

## 8. Limitations

- The test machine has 2 CPUs, so compare response-time numbers **only within this table** (a single request itself takes 65 ms).
- Each situation was run only once per version. Differences of 1% or about 1 s may be chance (the same B crash run gave 14.1, 15.0, 15.1 and 14.3 s over four runs).
- The app servers simulate work with `sleep`, so the CPU doesn't blow up under a spike. For a real service, A's spike would be worse.
