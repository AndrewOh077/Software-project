# ResiliGuard: Technical Report

## Abstract

ResiliGuard is a small web platform that detects failing servers and repairs itself without a human. Three app servers sit behind a rate-limiting Gateway. A Controller checks every server each second, restarts failed ones and gradually re-admits them. An AI detector warns about servers that are alive but sick. We ran the same traffic and failures under three protection levels on real Docker containers, then ran a 10,000-run simulation to check how much of the result was luck.

Key results:

- **Crash recovery in 15 seconds.** With rules, a crashed server was detected in about 1 s and back to full traffic in 15.0 s. Without protection it never recovered on its own.
- **0% errors during a crash.** Users saw 0.0% errors with protection, versus 6.6% without it, and 100% of critical requests succeeded.
- **Failed requests cut by about 80%.** Across three failure types, failed requests fell from 3.3% to 0.7% with rules and 0.6% with rules and AI.
- **Sick servers caught only by the AI.** The AI noticed a server returning 30% errors in 20 s and a slow server in 10 s, with 0 false alarms. The health check never noticed either.
- **The AI does not slow recovery.** Rules + AI recovered in 16.2 s, but an A/A test shows a 1.2 s gap happens by chance in about one of three identical pairs of runs.

![Project website: the headline result](images/site-hero.png)
*The project website ([andrewoh077.github.io/Software-project](https://andrewoh077.github.io/Software-project/)) shows these results and replays real recorded failures.*

## 1. Problem

When a server behind a website crashes, users see errors until someone notices and restarts it. That can take minutes, and the person has to be awake. Two other failures are harder to see:

- **Traffic spikes.** Too many requests at once slow every server down, so even important requests time out.
- **Alive but sick servers.** A server can answer its health check while returning errors or responding slowly. A simple health check never catches this.

Our goal was a platform that handles all three automatically. It should keep critical requests working, and every claim should be backed by a measurement on real containers, not a diagram.

## 2. What we built

The system has four parts, each owned by one person and joined through small HTTP APIs. Everything runs with one command: `docker compose up -d --build`.

```mermaid
flowchart LR
    U[Users] --> G[Gateway<br/>rate limit, AIMD, 503]
    G --> A1[app1] & A2[app2] & A3[app3]
    A1 & A2 & A3 -- metrics --> P[Prometheus]
    P -- error rate, latency --> AI[AI<br/>anomaly detector]
    AI -- "POST /warning: weight 50% for 30 s" --> C[Controller<br/>detect, restart, ramp]
    C -- probe every 1 s, restart --> A1 & A2 & A3
    C -- set weights 10/25/50/100% --> G
```

Requests flow left to right through the Gateway. The Controller is the only part that restarts servers or changes their traffic weight; the AI path only sends it a warning.

| Part | Owner | What it does | Built with |
| --- | --- | --- | --- |
| App servers (app1–3) | Person 1 | Three copies of the same FastAPI service. Each has `/health` (alive?) and `/ready` (able to take traffic?) and can be told to fail on purpose. | FastAPI, Uvicorn, prometheus-client |
| Controller | Person 1 | Probes every server each second. After 3 failed checks it removes the server, restarts it, and brings it back at 10, 25, 50 then 100% of traffic. | Python standard library only |
| Gateway | Person 2 | The single entry point. Token-bucket rate limit, AIMD concurrency limit, priority for critical requests, and a 503 emergency mode. | FastAPI, httpx |
| Monitoring and AI | Person 3 | Prometheus and Grafana dashboards, plus an anomaly detector that sends the Controller an early warning. | Prometheus, Grafana, Python |

**Key design decisions**

1. **Liveness vs readiness.** `/health` decides whether to restart; `/ready` decides whether to send traffic. A slow server is never restarted, only given less traffic.
2. **Restart limit.** At most 3 restarts in 120 s, with 2, 4, 8 s backoff. After that the server is quarantined and a human is alerted, so a broken server cannot restart forever.
3. **Gradual return.** A recovered server gets 10% of traffic first. If it fails again, few users are affected.
4. **The AI can only warn.** A warning lowers a server's weight to 50% for 30 s and never restarts anything. Recovery still works if the AI is down (tested in scenario s8).
5. **No dependencies in the Controller.** The part that repairs everything else should have as little as possible that can break.

## 3. Experiment method

We tested in two ways: pass/fail scenario tests, and a three-mode comparison.

**Scenario tests.** A chaos tool (`chaos/chaos.py`) kills, stops, slows or breaks real containers. Thirteen automated end-to-end tests (s1–s9 plus early-warning checks) assert what must happen, for example "app2 is back to 100% traffic within 30 s". They run on every pull request in GitHub Actions. Twenty-four unit tests cover the Controller logic with a fake clock and fake Docker.

**Three-mode comparison.** We ran identical traffic and failures three times, changing only the protection level:

| Mode | Controller | Gateway limits | AI |
| --- | --- | --- | --- |
| A: No protection | Off | Off | Off |
| B: Rules | On | On | Off |
| C: Rules + AI | On | On | On |

Each mode faced five situations of 3 minutes with 20 users: normal, a spike to 150 users, app2 killed at 60 s, app3 returning 30% errors while still reporting healthy, and app3 slowed by 800 ms. We measured user-visible errors, critical-request success, p99 response time, requests handled and time to full recovery (MTTR). All runs used a 2-CPU machine.

**What each measurement means**

| Measurement | Definition | Better when |
| --- | --- | --- |
| Errors users saw | Share of all requests that failed (5xx or timeout) | Lower |
| Rejected on purpose (429) | Share of requests the Gateway refused quickly to protect the servers | Lower, unless it protects the rest |
| Critical requests succeeded | Share of high-priority requests (for example, a payment) that worked | Higher |
| p99 response time | 99% of requests were faster than this; it shows the slowest 1% | Lower |
| Requests handled | Total requests served in the 3-minute run | Higher |
| Recovery time (MTTR) | From the moment the chaos tool logged the crash to the Controller's "fully recovered" event, at 100% traffic | Lower |

The main settings used in every protected run were: health check every 1 s, 3 failed checks before a server is marked down, ramp of 10, 25, 50 and 100% traffic 3 s apart, at most 3 restarts in 120 s, Gateway rate limit of 50 requests/s and 30 concurrent requests per server, and an AI warning that halves a server's traffic for 30 s.

**Checking for luck.** Each three-mode situation was run once. To see how much of a difference could be chance, we also ran a simulation of 10,000 crashes, an A/A test and a false alarm test, described in Section 5.

## 4. Results

Across the three failure situations combined, errors seen by users fell from 3.3% with no protection to 0.7% with rules and 0.6% with rules and AI. All 13 scenario tests pass on real Docker.

Main results in one line each:

- **Crash:** with protection, app2 was back to full traffic in **15.0 s** (rules) and **16.2 s** (rules + AI). Users saw **0.0%** errors and **100%** of critical requests succeeded. Without protection, **6.6%** of requests failed and app2 stayed down until a person restarted it.
- **Quiet 30% errors:** failed requests dropped from **3.5%** (no protection) to **2.2%** (rules) and **1.8%** (rules + AI). Only the AI noticed the problem, after **20 s**.
- **Traffic spike:** the slowest 1% of requests took **2.2 s** without protection, **1.4 s** with rules and **0.9 s** with rules + AI. The system handled **10,095** requests with rules versus **6,602** without, a 53% increase, by rejecting about half the excess with a fast 429.
- **Slow server:** the slowest 1% stayed at **1.1 s** in all three modes. The AI noticed in **10 s**, but halving the server's traffic was not enough to help.
- **Normal traffic:** all three modes behaved the same (p99 of 320 ms, 0% errors), so protection costs nothing when nothing is wrong.

![Crash timeline](images/1-crash-timeline.png)

*Figure 1. Recorded crash run. Without protection, 20–24% of user requests failed until a person restarted app2. With rules + AI, failed requests stayed at 0% the whole time.*

| Without protection, 28 s after the crash | With rules + AI, 8 s after the crash |
| --- | --- |
| ![Replay, no protection](images/site-replay-no-protection.png) | ![Replay, rules + AI](images/site-replay-rules-ai.png) |

*The website replay of the same two runs. Left: app2 is down and 20% of requests are not served. Right: the Controller has already restarted app2, it is warming up at 10% traffic, and 0% of requests are failing.*

![Errors by mode](images/2-errors-by-mode.png)

*Figure 2. Requests that failed, by situation and protection level.*

![Traffic spike](images/3-spike.png)

*Figure 3. During the traffic spike, protection made the slowest requests faster and let the system serve more requests in total.*

Full numbers:

| Situation | Metric | A: No protection | B: Rules | C: Rules + AI |
| --- | --- | --- | --- | --- |
| app2 dies | Errors users saw | 6.6% | **0.0%** | **0.0%** |
| app2 dies | Critical requests succeeded | 93.8% | **100%** | **100%** |
| app2 dies | Time to full recovery (MTTR) | never | 15.0 s | 16.2 s |
| app3 returns 30% errors | Errors users saw | 3.5% | 2.2% | **1.8%** |
| app3 returns 30% errors | Rejected on purpose (429) | 0% | 9.2% | 6.9% |
| app3 returns 30% errors | Critical requests succeeded | 95.2% | 96.1% | **97.7%** |
| Traffic spike | p99 response time | 2,200 ms | 1,400 ms | **920 ms** |
| Traffic spike | Requests handled | 6,602 | 10,095 | **10,217** |
| Traffic spike | Rejected on purpose (429) | 0% | 48.1% | 49.6% |
| app3 slows down | p99 response time | 1,100 ms | 1,100 ms | 1,100 ms |

The AI was also scored on its own, using Mode B logs where it took no action. It noticed the 30% error server in 20 s and the slow server in 10 s, with zero false alarms. The Controller's health check never noticed either one. For a crashed server, the Controller saw the first failed check within 1.0 s.

Source: the team's three-mode run on 2026-11-23 (Mode B kill and errors re-recorded 2026-11-24), `docs/experiments.md` in the repository.

## 5. Why does the AI version look slower?

The AI did not make crash recovery slower. Recovery took 15.0 s with rules and 16.2 s with rules and AI, but a 1.2 s gap is normal run-to-run luck. Running the same setup twice produces a gap that large about one time in three.

**The AI does nothing during a crash.** A crashed server receives no traffic, so it produces no numbers for the AI to judge. In the recorded rules + AI crash run, every step was taken by the Controller:

| Time | What happened | Step length |
| --- | --- | --- |
| 62.3 s | app2 crashes | — |
| 63.4 s | Controller marks app2 down and restarts it | 1.1 s to detect |
| 67.4 s | app2 is ready again | 4.0 s to restart |
| 67.6 s | app2 gets 10% of traffic | — |
| 70.6 s | 25% | 3.0 s |
| 74.5 s | 50% | 3.9 s |
| 78.5 s | 100%: fully recovered | 4.0 s |

About 11 of the 15 s is the deliberate 10/25/50/100% ramp, which is the same with or without the AI. Each ramp step is set to 3 s but often takes about 4 s, because the Controller only moves to the next step on its once-per-second check.

**Simulation: 10,000 crashes with identical settings.** We drove the real Controller code (`controller/core.py`) with the team's test fakes and a simulated clock. Only chance factors varied: the moment of the crash within the 1 s check cycle, the container restart time (3.3–4.0 s), and the delay before the chaos tool records the crash (0.2–1.2 s).

| Result over 10,000 runs | Value |
| --- | --- |
| Average recovery time | 15.4 s |
| Fastest run | 14.3 s |
| Slowest run | 16.6 s |
| Spread between fastest and slowest | 2.3 s |
| Standard deviation | 0.42 s |

![Recovery simulation](images/4-recovery-simulation.png)

*Figure 4. 10,000 simulated crashes with identical settings. Both recorded results fall inside the normal spread.*

The simulated average of 15.4 s is close to the team's real average of 15.1 s across four runs (15.0, 14.1, 16.2 and 15.0 s). The real runs vary about twice as much (standard deviation 0.86 s), because the 2-CPU test machine adds load noise that the simulation does not model. We added that extra noise for the tests below.

**A/A test.** An A/A test compares a setup with itself. The true difference is zero, so any gap it shows is pure chance, and it tells us how big a gap must be before it means anything. We drew 100,000 pairs of runs of the same rules-only setup.

| A/A result | Timing noise only | With real machine noise |
| --- | --- | --- |
| Second run slower than the first | 50% of pairs | 50% of pairs |
| Gap of 1.2 s or more | 4% of pairs | 33% of pairs |
| 95% of gaps fall within | ±1.2 s | ±2.4 s |

![A/A test](images/5-aa-test.png)

*Figure 5. A/A test: the gap between two runs of the same setup. Orange bars are gaps of 1.2 s or more, which happen about one time in three by chance alone.*

Our 1.2 s gap between rules and rules + AI sits well inside the ±2.4 s range that chance alone produces. Each mode was run only once, so the experiment cannot tell the two apart.

**False positive rate.** A false positive is a false alarm: the test says there is a difference, or a problem, when there is none. It matters in two places.

1. *Comparing modes.* We ran Welch's t-test at the 5% level on 20,000 A/A pairs for each sample size. It wrongly reported a difference 4.4% of the time with 5 runs per mode and 4.8% with 10, matching the expected 5%. To reliably detect a real 1.2 s difference, each mode needs about 10 runs (smallest detectable gap: 1.5 s with 5 runs, 1.1 s with 10, 0.6 s with 30). Comparing many metrics raises the risk: with 10 metrics, the chance that at least one shows a false "win" is 40%.
2. *The AI detector.* We ran the team's detector (`ai/anomaly.py`, z-score method) on 200 simulated hours of normal traffic, about 432,000 checks resampled from real normal metrics. It raised **0 false alarms**. On deliberately noisier traffic it wrongly flagged 6.6% of single checks. The live setting only warns after **2 bad checks in a row**, which cut that to 0.42%, a 16-fold reduction.

That 2-in-a-row rule is where the AI's repeated checking really does cost time, but in detection, not crash recovery. Each check covers 5 s, so waiting for a second bad check adds about 5 s before the AI warns. This is part of why the AI took 20 s to notice the server returning 30% errors and 10 s to notice the slow server. We accept the delay because it removes most false alarms.

The real normal data contains only 262 checks. With 0 false alarms in 262 checks, we can only say the true false alarm rate is below about 1.1% per check (95% confidence, rule of three).

## 6. Limitations and next steps

| Limitation | Evidence | What we would change |
| --- | --- | --- |
| AIMD punishes healthy servers | With one server at 30% errors, 9.2% of requests were rejected, including ones bound for healthy servers. AIMD halves the global limit on every failed response. | Keep a concurrency limit per server, or count failures over a short window before reducing. |
| A 50% weight cut is not enough for a slow server | The AI noticed in 10 s, but p99 stayed at 1,100 ms in all three modes. | Scale the cut by the warning's anomaly score, down to 0% for a very slow server. |
| One run per situation | Running the same Mode B twice gave 14.1 s and 15.0 s MTTR. Differences of about 1 s or 1% may be chance. | Repeat each run 5 times and report the median and range. |
| Small, simulated test machine | A 2-CPU machine where app servers simulate work with `sleep`. A real service under a spike would use more CPU. | Run on a larger machine with a CPU-bound workload. |
| Single host | Everything runs on one Docker host, so the host itself is a single point of failure. | Move to Kubernetes across several machines and compare its built-in probes with our Controller. |

The first two are the most useful findings: the experiment showed exactly where each part's design falls short and by how much.

## 7. Conclusion

ResiliGuard met its goal: it recovered from every failure we injected without a human, and it kept critical requests working. With rule-based protection, a crashed server was detected in about 1 s and back to full traffic in 15 s. Users saw 0.0% errors, compared with 6.6% when nothing was protecting the system. Across all three failure types, failed requests fell from 3.3% to 0.7% with rules and 0.6% with rules and AI.

Each layer handles a different kind of failure. The Controller fixes servers that are dead. The Gateway protects everything during traffic spikes: it cut the slowest 1% of response times from 2.2 s to 1.4 s (0.9 s with the AI) and handled 53% more requests. The AI is the only part that notices servers that are alive but sick, catching a server returning 30% errors in 20 s, which the health check never caught.

The AI version did not recover more slowly. Our 10,000-run simulation and A/A test show that its 1.2 s longer recovery time is within normal luck, and the AI takes no action during a crash. The AI's real cost is about 5 s of extra detection time from its 2-in-a-row rule, which we keep because it cuts false alarms 16-fold.

The experiment also showed what to improve next: per-server limits so one sick server does not cause rejections on healthy ones, a stronger traffic cut for slow servers, and 10 or more runs per mode so that differences of about 1 s can be proven rather than guessed.
