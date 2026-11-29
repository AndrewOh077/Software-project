# Does the AI really cut errors? A/B test with an A/A check

Scenario: app3 fails 30% of requests while still reporting healthy
(`loadtest/scenario.py`, `errors`, 3 minutes).
Mode B = rules only, Mode C = rules + AI. Same gateway and controller; only the AI watcher differs.
5 runs of B and 5 of C on the real services, alternating B and C. Script: `experiments/ab_test.py`.

## Answer

**Yes.** The AI cut errors from 1.93% to 1.02%; a difference this large happens by chance in 0.8% of splits (exact permutation test).

| Metric | B: rules (mean ± sd) | C: rules + AI | C − B (95% bootstrap interval) | p, permutation | p, Welch |
|---|---|---|---|---|---|
| errors | 1.93% ± 0.18% | 1.02% ± 0.12% | -0.91% (-1.08% to -0.73%) | 0.008 | 0.000 |
| rejected | 0.00% ± 0.00% | 0.00% ± 0.00% | +0.00% (+0.00% to +0.00%) | 1.000 | 1.000 |
| critical_ok | 96.67% ± 0.68% | 98.62% ± 0.50% | +1.95% (+1.31% to +2.62%) | 0.008 | 0.001 |

## Is the test itself trustworthy? A/A check

An A/A test compares a setup with itself, so every "difference" it finds is a false positive.
Over 10,000 simulated A/A experiments (5 vs 5 runs, both drawn from Mode B's real spread),
Welch's t-test said "different" **4.18%** of the time (4.76% using Mode C's spread),
close to the 5% it promises. Over 10,000 simulated A/B experiments with this effect size,
5 runs per arm detect it **100.00%** of the time (power).

## AI false alarms on normal traffic

Trained on Mode B's normal run, scored on the normal runs of Modes A and C, which it never saw:
**0 false alarms in 202 checks** (5 s each, per server); with 0 in 202, the true rate is below 1.5% (95%, rule of three).

## Every run

| Run | Requests | Errors | Rejected on purpose |
|---|---|---|---|
| B-1 | 3570 | 1.99% | 0.00% |
| B-2 | 3570 | 1.88% | 0.00% |
| B-3 | 3570 | 1.65% | 0.00% |
| B-4 | 3570 | 2.13% | 0.00% |
| B-5 | 3570 | 2.02% | 0.00% |
| C-1 | 3570 | 1.06% | 0.00% |
| C-2 | 3570 | 0.87% | 0.00% |
| C-3 | 3570 | 1.18% | 0.00% |
| C-4 | 3570 | 0.92% | 0.00% |
| C-5 | 3570 | 1.06% | 0.00% |

Limits: one 2-CPU machine; runs are 3 minutes; the simulations reuse the real runs' spread,
so they can only be as representative as 5 + 5 runs are.
