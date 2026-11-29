# ResiliGuard: a self-healing web platform

When a server crashes, fails quietly or slows down, ResiliGuard **notices, moves traffic away, repairs it and
brings it back step by step**, and an AI warns about servers that still *say* they are fine.
Built by three first-year students at the University of Waterloo.

[![CI](https://github.com/AndrewOh077/Software-project/actions/workflows/ci.yml/badge.svg)](https://github.com/AndrewOh077/Software-project/actions/workflows/ci.yml)

**🌐 Live demo:** https://andrewoh077.github.io/Software-project/ ·
replay real recorded failures, or break the servers yourself in a simulator
(or open `site/index.html` locally).

## Results

The same traffic and the same faults, run against the real code with three levels of protection
(`docs/experiments.md`):

| During faults | No protection | Rules (controller + gateway) | Rules + AI |
|---|---|---|---|
| Requests that failed | 1.2% | 0.6% | **0.4%** |
| A crashed server back to full service | never | 14.3 s | 14.2 s |
| A server failing quietly is noticed after | never | never | **21 s** |
| Critical requests (e.g. payments) that worked | 98.4% | 99.0% | **99.3%** |

Measured on a 2-CPU test machine, 3-minute scenarios, Nov 2026. On a Windows laptop the controller
alone detects a crash in about 3 s and recovers it in about 13.5 s.

**Found → fixed → measured.** The first run exposed two Gateway problems. A sick server shrank one shared limit and
the Gateway turned away healthy traffic (**9.2% → 3.3%** after giving each server its own limit), and failover gave up
when a server died during its turn (crash errors with no protection **6.6% → 0.0%**). Details in
[`docs/experiments.md`](docs/experiments.md#5-found-fixed-measured-gateway-2026-11-29).

**Is the AI's effect real?** An A/B test with 5 real runs per arm (AI off vs on, hidden 30% fault) cut errors from
**1.93% to 1.02%**; every AI run beat every non-AI run (permutation p = 0.008). An A/A check over 10,000 simulated
experiments showed the test's own false-positive rate is 4.2%, close to the 5% it should be
([`experiments/results/ab-test.md`](experiments/results/ab-test.md)).

## How it works

```mermaid
flowchart LR
  U[Users] --> G[Gateway]
  G --> A1[app1] & A2[app2] & A3[app3]
  C[Controller] -- checks every 1 s, restarts --> A1 & A2 & A3
  C -- sets each server's share --> G
  A1 & A2 & A3 --> P[Prometheus]
  P --> AI[AI watcher]
  AI -. warning .-> C
```

1. **Notice.** The controller checks every server every second. One miss: traffic moves away. Three in a row: down.
2. **Repair.** It restarts the server and gives traffic back slowly: 10 → 25 → 50 → 100%.
   A server that keeps crashing (4 times in 2 minutes) is quarantined for a human, and if no server is left the
   gateway switches to emergency mode (critical requests only).
3. **Warn early.** Some failures pass every health check (a server returning 30% errors, or one that got slow).
   The AI watches each server's error rate and response time, and after two bad 5-second windows tells the
   controller, which halves that server's traffic for 30 s. **The AI only warns; it never restarts anything**,
   so the rules keep working even if the AI is wrong or off.

## Quick start (5 minutes)

You need Docker Desktop, Python 3.10+ and Git.

```powershell
git clone https://github.com/AndrewOh077/Software-project.git
cd Software-project
docker compose up -d --build                  # first build takes a few minutes
python -m unittest discover -s tests/unit     # 24 tests, no Docker needed
docker kill app2                              # break a server
```

About 20 seconds later http://localhost:9100/status shows app2 back at `HEALTHY` with `restarts_total: 1`,
and http://localhost:9100/incidents shows how long the outage lasted. Stop everything with `docker compose down`.

| Address | What you see |
|---|---|
| http://localhost:8080/work?ms=50 | A user request through the gateway |
| http://localhost:8080/admin/backends | Which servers the gateway uses, their weights, and the mode |
| http://localhost:9100/status | Every server's state as the controller sees it |
| http://localhost:3000 | Grafana dashboard (servers, gateway, controller, AI) |
| http://localhost:8001 | app1 directly (`{"server":"app1",...}`) |

## Try it yourself

Watch the controller in one terminal (`docker compose logs -f controller`) and break things in another:

| Try | Command | What should happen |
|---|---|---|
| Crash a server | `python chaos/chaos.py kill app2` | `HEALTHY → SUSPECT → DOWN → RESTARTING → WARMING → HEALTHY` in about 15 s |
| Freeze one | `python chaos/chaos.py pause app2` | Same path as a crash: the frozen server stops answering checks |
| Crash all three | `docker kill app1 app2 app3` | `EMERGENCY MODE ON`, then off 10 s after all are back |
| Keep crashing one | `python chaos/chaos.py kill app3`, four times within 2 minutes | 4th time: `QUARANTINED`. Release with `curl.exe -X POST localhost:9100/admin/release/app3` |
| A fault a restart can't fix | `python chaos/chaos.py break app2` | Quarantined after 3 restarts. `fix app2`, then release it as above |
| Send an AI warning by hand | see below | app1's weight drops to 50 for 30 s |

```powershell
curl.exe -X POST localhost:9100/warning -H "Content-Type: application/json" -d '{\"server\": \"app1\", \"score\": 0.9, \"reason\": \"test\"}'
```

## Run the full experiment

```powershell
pip install -r requirements-p3.txt
python experiments/run_all.py                 # about 25 minutes: 3 modes x 5 scenarios + AI + report
```

It writes `experiments/results/report.html` (charts), `three-mode.md` (the table above, in full),
`postmortems/` (an incident report for every outage) and rebuilds the website in `site/`.
Run one load test on its own with `$env:SCENARIO="kill"` (`normal | spike | kill | errors | slow`) and
`python -m locust -f loadtest/scenario.py --headless --host http://localhost:8080`.

## What's in the repo

| Folder | What it is | Owner |
|---|---|---|
| `app/` | The web server; the same code runs as app1, app2 and app3 | Person 1 |
| `controller/` | The self-healing controller: checks, restarts, ramps traffic back, quarantine, emergency mode, incident records | Person 1 |
| `chaos/` | Breaks servers on purpose (kill, pause, slow, errors, break, fix) and logs every fault | Person 1 |
| `gateway/` | The single entry point: weighted round robin, failover, rate limits, adaptive concurrency (AIMD), emergency mode | Person 2 |
| `prometheus/`, `grafana/`, `monitoring/` | Metrics every 2 s and the Grafana dashboard | Person 3 |
| `loadtest/` | Locust load tests: normal, spike, crash, quiet errors, slowdown | Person 3 |
| `ai/` | Anomaly detection (z-score, Isolation Forest), early warnings, incident postmortems | Person 3 |
| `experiments/` | MTTR, the three-mode experiment, results page, website builder | Person 3 |
| `site/` | The project website (replay + simulator), published by GitHub Pages | Person 3 |
| `tests/` | `unit/` (controller logic), `e2e/` (real failure scenarios), `p3/` (monitoring, AI, experiments) | all |
| `docs/` | Detailed guides, listed below | all |
| `scripts/` | Traffic generator, dashboard generator, fresh-clone check | all |

## Testing

| What | Command | Time |
|---|---|---|
| Controller logic | `python -m unittest discover -s tests/unit` | seconds, no Docker |
| Monitoring, AI, experiments | `python -m pytest -q tests/p3` | seconds, no Docker |
| The failure scenarios, on the real stack | `python -m unittest discover -s tests/e2e -v` (set `$env:REAL_GATEWAY="1"` for the gateway tests) | 5–8 min |
| Everything from a fresh clone | `powershell -ExecutionPolicy Bypass -File scripts\fresh_clone_check.ps1` (Mac/Linux: `./scripts/fresh_clone_check.sh`) | several minutes |

GitHub Actions runs all of these on every push and pull request, and rebuilds from scratch every Monday to catch
breakage from image or package updates.

## Reference

<details>
<summary><b>Controller</b>: states, settings, API</summary>

Full guide: [`docs/controller.md`](docs/controller.md).

```
HEALTHY → SUSPECT → DOWN        no answer 3 times in a row: removed from the gateway
DOWN → RESTARTING               docker restart
RESTARTING → WARMING            alive again, traffic 10% → 25% → 50% → 100%
WARMING → HEALTHY               recovered (recovery_s = time taken)
```

A server that is alive but not ready gets 15 s before it is restarted. Each incident is written to
`data/incidents.jsonl` with start, end, duration, servers, restarts and a timeline; one incident can cover
several servers and closes only when all are healthy.

| Setting | Default | Meaning |
|---|---|---|
| `FAIL_THRESHOLD` | 3 | Missed checks in a row before a server is down |
| `MAX_RESTARTS` / `RESTART_WINDOW_S` | 3 / 120 | Restarts allowed within this many seconds before quarantine |
| `RAMP_WEIGHTS` | 10,25,50,100 | Traffic steps when a server comes back |
| `NOT_READY_GRACE_S` | 15 | Seconds to wait for a server that is alive but can't work |
| `READY_TIMEOUT_S` | 15 | Seconds a restarted server has to become ready |
| `EXIT_STABLE_S` | 10 | Seconds of stability before emergency mode turns off |
| `WARN_WEIGHT` / `WARN_DURATION_S` | 50 / 30 | Traffic share and duration after an AI warning |

API on `localhost:9100`: `/status`, `/metrics`, `/events`, `/incidents`, `POST /warning`,
`POST /admin/release/{server}`. Set these under the controller's `environment:` in `docker-compose.yml`.
</details>

<details>
<summary><b>Gateway</b>: features, endpoints, errors, settings</summary>

The gateway never removes servers on its own: deciding that a server failed is the controller's job, and the
gateway follows its `disable / enable / weight / mode` commands.

| Feature | What it does |
|---|---|
| Weighted round robin | Sends `/work` to enabled servers in proportion to their weight |
| Failover | If a server can't be reached or times out, tries every other enabled server once; all failed: `503` |
| Rate limiting | Token bucket with priorities; over the limit: `429` + `Retry-After: 1` |
| AIMD concurrency limit | One limit per server: `CONCURRENCY_PER_BACKEND` × (weight ÷ 100); grows slowly, halves when *that* server fails; a full server passes the request to the next; `429` only when all are full |
| Emergency mode | Only `critical` requests are accepted; the rest get `503` |

Priorities (`/work?priority=`): `critical` skips every limit and passes in emergency mode; `normal` (default) needs a
token; `low` is refused first once tokens drop below half the bucket.

| Endpoint | Description |
|---|---|
| `GET /work` | A user request; query parameters go to the server as-is |
| `GET /route`, `GET /health` | Next server to be picked; whether the gateway is alive |
| `GET /admin/backends` | Each server's `enabled` and `weight`, and the `mode` |
| `POST /admin/backends/{name}/disable` · `/enable` · `/weight` (`{"weight": 0-100}`) | Controller commands |
| `POST /admin/mode` | `{"mode": "normal"}` or `{"mode": "emergency"}` |
| `GET /admin/calls`, `GET /metrics` | Last 200 controller commands; mode, enabled servers, concurrency (JSON) |

| Situation | Response |
|---|---|
| Over the rate limit / concurrency limit | `429` |
| Non-critical request in emergency mode, or no reachable server | `503` |
| Unknown server name / weight not 0–100 | `404` / `400` |
| Server answers 5xx | Passed through as-is (not retried) |

| Setting | Default | Meaning |
|---|---|---|
| `REQUEST_TIMEOUT` | 3 | Seconds to wait for a server |
| `RATE_LIMIT_RPS` / `RATE_LIMIT_BURST` | 50 / 100 | Requests per second / bucket size |
| `LOW_PRIORITY_RESERVE` | 0.5 | `low` is refused below this share of the bucket |
| `CONCURRENCY_PER_BACKEND` | 30 | Concurrent requests per server (each server has its own limit) |
| `AIMD_INCREASE_PER_S` / `AIMD_DECREASE_FACTOR` | 5 / 0.5 | Limit growth per second / multiplier on failure |
</details>

<details>
<summary><b>Monitoring, AI and experiments</b></summary>

Full guide: [`docs/person3.md`](docs/person3.md).

- **Metrics**: Prometheus scrapes the apps, controller, gateway (through `monitoring/gateway_exporter.py`, because the
  gateway's `/metrics` is JSON) and the AI every 2 s. The Grafana dashboard is generated by `scripts/gen_dashboard.py`.
- **AI early warning** (`ai/anomaly.py`): learns normal error rate and p95 latency per server
  (`collect` → `train` → `watch`), flags a server when it is more than 3 standard deviations off twice in a row,
  and warns the controller again every 30 s while it stays sick.
- **Postmortems** (`python -m ai.incident`): estimates the cause of each incident from symptoms only, with rules or an
  optional LLM (Ollama or an OpenAI-compatible API, configured in `.env`). The LLM can only pick from an allowlist of
  actions, and nothing it suggests is executed.
- **Ground truth** for every score is `data/chaos.jsonl`, written by the chaos tool, never by the thing being scored.
</details>

<details>
<summary><b>Website</b></summary>

`site/` is built by `python experiments/build_site.py` from the recorded runs (`run_all.py` calls it).
The replay plays back the real runs; the simulator in `site/sim.js` is a small model that uses the controller's real
settings. `.github/workflows/pages.yml` publishes `site/` from main to https://andrewoh077.github.io/Software-project/
(one-time setup by a repo admin: Settings → Pages → Source: "GitHub Actions").
</details>

## Docs

| Doc | What's in it |
|---|---|
| [`docs/technical-report.md`](docs/technical-report.md) | **Technical report**: problem, design, method, results, weaknesses found |
| [`docs/controller.md`](docs/controller.md) | How the controller decides, its states and API, and how the AI warning plugs in |
| [`docs/scenarios.md`](docs/scenarios.md) | The 8 required failure scenarios and the test for each |
| [`docs/experiments.md`](docs/experiments.md) | The three-mode experiment: method, full results, findings, limits |
| [`docs/person3.md`](docs/person3.md) | Monitoring, load tests, MTTR, AI and the experiment pipeline |
| [`docs/decisions.md`](docs/decisions.md) | Why we chose each option (own gateway, AI off the request path, Grafana, ...) |
| [`docs/team-plan.md`](docs/team-plan.md) | The 12-week plan and who did what each week |

## Team

| | Built | GitHub |
|---|---|---|
| Person 1 | App servers, self-healing controller, chaos tool, scenario tests, CI | [@AndrewOh077](https://github.com/AndrewOh077) |
| Person 2 | Gateway: routing, failover, rate limits, adaptive concurrency, emergency mode | [@j2346lee](https://github.com/j2346lee) |
| Person 3 | Monitoring, load tests, AI early warning, postmortems, experiments, website | [@Samuel0720-source](https://github.com/Samuel0720-source) |
