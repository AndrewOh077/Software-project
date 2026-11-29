# ResiliGuard: Technical Report

## Abstract

ResiliGuard is a small web platform that detects failing servers and repairs itself without a human. Three app servers sit behind a rate-limiting Gateway. A Controller restarts failed servers and gradually re-admits them, and an AI detector warns about servers that are alive but sick. We ran the same traffic and failures under three protection levels on real Docker containers. With rules alone, a crashed server was detected in about 1 s and fully recovered in 14.3 s; without the Controller it never came back. Adding the AI cut errors from a silently failing server from 1.7% to 1.1%. The first run also exposed two Gateway weaknesses; we fixed both and measured the effect (Section 6).

## 1. Problem

When a server behind a website crashes, users see errors until someone notices and restarts it. That can take minutes, and someone has to be awake. Two other failures are harder to see:

- **Traffic spikes.** Too many requests at once slow every server down, so even important requests time out.
- **Alive but sick servers.** A server can pass its health check while returning errors or responding slowly. A simple health check never catches this.

Our goal was a platform that handles all three automatically and keeps critical requests working. Every claim had to be backed by a measurement on real containers.

## 2. What we built

The system has four parts. Each is owned by one person, and they talk to each other through small HTTP APIs. Everything runs with one command: `docker compose up -d --build`.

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

| Part | Owner | What it does | Built with |
|---|---|---|---|
| App servers (app1–3) | Person 1 | Three copies of the same FastAPI service. Each has `/health` (alive?) and `/ready` (able to take traffic?) and can be told to fail on purpose. | FastAPI, Uvicorn, prometheus-client |
| Controller | Person 1 | Probes every server each second. After 3 failed checks it removes the server, restarts it, and brings it back at 10, 25, 50, then 100% of traffic. | Python standard library only |
| Gateway | Person 2 | The single entry point. Token-bucket rate limit, AIMD concurrency limit, priority for critical requests, and a 503 emergency mode. | FastAPI, httpx |
| Monitoring and AI | Person 3 | Prometheus and Grafana dashboards, plus an anomaly detector that sends the Controller an early warning. | Prometheus, Grafana, Python |

**Key design decisions**

1. **Liveness vs readiness.** `/health` decides whether to restart a server; `/ready` decides whether to send it traffic. A slow server is never restarted, only given less traffic.
2. **Restart limit.** At most 3 restarts in 120 s, with 2, 4 and 8 s backoff. After that the server is quarantined and a human is alerted, so a broken server cannot restart forever.
3. **Gradual return.** A recovered server gets 10% of traffic first. If it fails again, few users are affected.
4. **The AI can only warn.** A warning lowers a server's weight to 50% for 30 s and never restarts anything. Recovery still works when the AI is down (tested in scenario s8).
5. **No dependencies in the Controller.** The part that repairs everything else should have as little as possible that can break.

## 3. Experiment method

We tested in two ways.

**Scenario tests.** A chaos tool (`chaos/chaos.py`) kills, stops, slows or breaks real containers. Thirteen automated end-to-end tests (s1–s9 plus early-warning checks) check what must happen, for example "app2 is back to 100% traffic within 30 s". They run on every pull request in GitHub Actions. Twenty-four unit tests cover the Controller logic with a fake clock and fake Docker.

**Three-mode comparison.** We ran identical traffic and failures three times, changing only the protection level.

| Mode | Controller | Gateway limits | AI |
|---|---|---|---|
| A: No protection | Off | Off | Off |
| B: Rules | On | On | Off |
| C: Rules + AI | On | On | On |

Each mode faced five 3-minute situations with 20 users:
- normal traffic
- a spike to 150 users
- app2 killed at 60 s
- app3 returning 30% errors while still reporting healthy
- app3 slowed by 800 ms

We measured user-visible errors, critical-request success, p99 response time, requests handled, and time to full recovery (MTTR). All runs used a 2-CPU machine.

## 4. Results

Across the three failure situations combined, errors seen by users fell from **1.2%** with no protection to **0.6%** with rules and **0.4%** with rules and AI. All 13 scenario tests pass on real Docker.

| Situation | Metric | A: No protection | B: Rules | C: Rules + AI |
|---|---|---|---|---|
| app2 dies | Errors users saw | 0.0% | 0.0% | 0.0% |
| app2 dies | Critical requests succeeded | 100% | 100% | 100% |
| app2 dies | Time to full recovery (MTTR) | never | **14.3 s** | **14.2 s** |
| app3 returns 30% errors | Errors users saw | 3.5% | 1.7% | **1.1%** |
| app3 returns 30% errors | Rejected on purpose (429) | 0% | 3.3% | 2.0% |
| app3 returns 30% errors | Critical requests succeeded | 95.2% | 96.9% | **97.8%** |
| Traffic spike | p99 response time | 2,200 ms | **740 ms** | 780 ms |
| Traffic spike | Requests handled | 6,602 | **10,199** | 10,194 |
| Traffic spike | Rejected on purpose (429) | 0% | 50.4% | 50.1% |
| app3 slows down | p99 response time | 1,100 ms | 1,100 ms | 1,100 ms |

We also scored the AI on its own, using Mode B logs where it took no action. It noticed the server returning 30% errors in 21 s and the slow server in 16 s (10 s in the first run), with zero false alarms. The Controller's health check never noticed either one. For a crashed server, the Controller saw the first failed check within about 1 s.

*Source: the team's three-mode run, re-recorded on 2026-11-29 after the Gateway fixes in Section 6 (Mode A's runs other than the crash are from 2026-11-23), `docs/experiments.md`.*

## 5. What we learned

**From the results**

1. **Rules handle dead servers; only the AI sees sick ones.** A server returning 30% errors still answers `/health`, so rule-based checks are blind to it. Liveness checks and behaviour-based detection solve different problems.
2. **Rejecting early protects everyone.** During the spike the Gateway refused about half the requests with a fast 429. That cut p99 from 2.2 s to 0.74 s and let the system handle 54% more requests. No critical request was refused.
3. **Saying no is part of reliability.** Mode A rejected nothing and still served the fewest requests, because every request waited in the same slow queue.

**From testing on real Docker** (bugs that our unit tests with fakes did not catch)

1. **A lock held during restart froze the Controller.** `docker restart` takes seconds. While the restart held the lock, the Controller could not check the other servers, and test s8 timed out. We moved the restart to a background thread.
2. **Slow DNS for stopped containers delayed detection.** Looking up a stopped container's name took seconds, so one dead server slowed checks on the healthy ones. We now probe all servers in parallel with a hard deadline. Recovery in our scenario test improved from 16 s to 13.5 s.
3. **Repeated tests tripped the restart limit.** Running tests back to back hit the restart limit and quarantined servers. We made the admin `release` endpoint also clear the restart history.

The lesson: a fake clock and fake Docker verify the logic, but timing bugs only appear against the real thing. Each bug got a regression test.

## 6. Limitations and next steps

| Limitation | Evidence | What we would change |
|---|---|---|
| A 50% weight cut is not enough for a slow server | The AI noticed in 10 s, but p99 stayed at 1,100 ms in all three modes. | Scale the cut by the warning's anomaly score, down to 0% for a very slow server. |
| One run per situation | Four runs of Mode B's crash gave 14.1, 15.0, 15.1 and 14.3 s MTTR. Differences of about 1 s or 1% may be chance. | Repeat each run 5 times and report the median and range. |
| Small, simulated test machine | A 2-CPU machine where app servers simulate work with `sleep`. A real service under a spike would use more CPU. | Run on a larger machine with a CPU-bound workload. |
| Single host | Everything runs on one Docker host, so the host itself is a single point of failure. | Move to Kubernetes across several machines and compare its built-in probes with our Controller. |

**Fixed after the first run.** Two Gateway problems the first experiment exposed are now fixed and re-measured:

| Problem | Fix | Before → after |
|---|---|---|
| AIMD punished healthy servers: one shared limit was halved on every failed response, so one sick server made the Gateway turn away traffic for healthy ones | A limit per server; a failure halves only that server's limit, a full server passes the request on, `429` only when all are full | Rejected during the quiet failure: B 9.2% → 3.3%, C 6.9% → 2.0% |
| Failover gave up: the weighted pool hands out one server many times in a row, so the retry picked the dead server again and returned `503` | Retry every other enabled server once | Crash with no protection: errors 6.6% → 0.0%, critical 93.8% → 100% |

The experiment showed exactly where each part's design fell short and by how much, and re-running it proved the fixes.
