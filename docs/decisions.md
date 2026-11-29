# Decision Log

Every time we choose one option over another, write 2–3 lines here.
Interview questions like "why token bucket?" are answered directly from this file.

> Kept as written during the project. D-005, D-009 and D-010 come from the early weeks, when Person 3 built
> against fake servers before the real app, gateway and controller existed; the final numbers are in
> [`experiments.md`](experiments.md) and [`technical-report.md`](technical-report.md).

Format:

```
## D-00X — <title>  (YYYY-MM-DD, who)
**Chose:** ...
**Instead of:** ...
**Why:** ...
```

---

## D-001 — Build our own gateway instead of configuring Nginx  (2026-11, team)
**Chose:** Custom FastAPI gateway.
**Instead of:** Nginx / HAProxy config.
**Why:** Writing load balancing, health checks, rate limiting and priority handling ourselves shows we understand how they work, and gives us full control for the experiment modes.

## D-002 — AI is not on the request path  (2026-11, team)
**Chose:** AI only detects and suggests; fixed code performs actions.
**Instead of:** Letting an LLM route or approve every request.
**Why:** LLMs are slow and non-deterministic. The system must keep working even if the AI is down.

## D-003 — Grafana instead of a custom React dashboard  (2026-11, team)
**Chose:** Grafana.
**Instead of:** Building a React dashboard.
**Why:** Saves weeks; that time goes to the AI and experiments, which are the unique part.

## D-004 — Local Docker Compose, cloud optional  (2026-11, team)
**Chose:** Run everything locally with Docker Compose.
**Instead of:** Deploying to AWS/GCP from the start.
**Why:** C$0 cost, anyone can reproduce it from the README.

## D-005 — Build monitoring against fakes first  (2026-11-13, Person 3)
**Chose:** Fake app servers + a stub gateway that speak the exact contracts.
**Instead of:** Waiting for the real app servers and gateway.
**Why:** All three people work in parallel (timeline Week 1–3). Because everything depends only on the contract names, swapping in the real services changes nothing in Prometheus, Grafana or Locust.

## D-006 — Grafana dashboard as code  (2026-11-13, Person 3)
**Chose:** A Python script generates the dashboard JSON; a test checks it is up to date.
**Instead of:** Clicking panels in the Grafana UI and exporting.
**Why:** Every PromQL query is reviewable in a PR, and a test fails if a panel uses a metric name that is not in docs/contracts.md.

## D-007 — 1 Locust user ≈ 1 request per second  (2026-11-13, Person 3)
**Chose:** `constant_pacing(1)` for every user.
**Instead of:** Random waits between requests.
**Why:** "150 users" then means "about 150 req/s", which makes scenarios and graphs easy to compare and explain.

## D-008 — Count on-purpose rejections separately from errors  (2026-11-13, Person 3)
**Chose:** A 429/503 is a "rejection" only if its body has the Contract 5a `error` field; anything else is an error.
**Instead of:** Treating every non-200 as a failure.
**Why:** During a spike, a fast 429 means protection is working. Mixing it with crashes would make Mode B look worse than Mode A.

## D-009 — Readiness is not liveness  (2026-11-13, Person 3)
**Chose:** In the stub gateway, "warming up" or "overloaded" pauses traffic but does not count as a failure or write an incident event.
**Instead of:** Treating every non-ready answer as dead.
**Why:** Otherwise every restart or startup pollutes events.jsonl and makes the MTTR numbers wrong.

## D-010 — MTTR is measured from the event log, not from Grafana  (2026-11-14, Person 3)
**Chose:** Compute MTTR from `events.jsonl` timestamps (`server_killed` → `backend_marked_healthy`).
**Instead of:** Reading it off Prometheus graphs.
**Why:** Prometheus only samples every 5 s, so MTTR from graphs is off by up to 5 s. Event timestamps are exact to the millisecond, and the same file works for every mode (A/B/C) and every run.

## D-011 — AI watches error ratio and p95 latency, trained on a clean run  (2026-11-20, Person 3)
**Chose:** Two numbers per server every 5 s (5xx share, p95 latency). Both detectors learn "normal" from one normal-scenario run only. Default live detector: z-score, alert after 2 bad samples in a row.
**Instead of:** Request rate (a traffic spike is not a sick server), or Isolation Forest as the default.
**Why:** On real fake-stack runs both detectors caught the hidden 30%-error fault in 14 s with 0 false alarms, but Isolation Forest still raised 1 false alarm during the spike. With only two features the forest adds nothing; revisit when we add more features. Kills stay the health check's job (0.1 s).

## D-012 — Score everything against the chaos log, on the real services  (2026-11-23, Person 3)
**Chose:** Replace the fakes with the team's real app, gateway and controller; take the ground truth for MTTR and AI scores from `data/chaos.jsonl` (written by Person 1's chaos tool) and the controller's `events.jsonl`.
**Instead of:** Keeping the fake stack, or labelling faults by hand.
**Why:** Numbers only count if they come from the real system and from a log the thing being scored did not write. On the real services the AI caught the hidden 30%-error fault in 20 s and the slow server in 10 s, with 0 false alarms.

## D-013 — One concurrency limit per server, and real failover  (2026-11-29, Person 3 with Person 2's agreement)
**Chose:** Each backend keeps its own AIMD limit; a failure halves only that backend's limit, and a full backend passes the request to the next. Failover retries every other enabled backend once.
**Instead of:** One shared limit halved on any failure, and retrying whatever the weighted pool returns next.
**Why:** The experiment showed the shared limit made one sick server cost healthy traffic (9.2% turned away), and the pool's long runs meant a retry hit the dead server again. After the change: 3.3% turned away, and 0.0% errors on a crash even with no controller.

