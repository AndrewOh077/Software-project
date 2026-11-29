# Final experiment: 3 protection modes, same scenarios

A = no protection (controller off, gateway limits off) · B = rules (controller + gateway limits) · C = rules + AI early warning.
Real services on a 2-CPU test machine, 3-minute scenarios, re-recorded 2026-11-29 after the Gateway fixes (per-server AIMD, real failover); Mode A's runs other than kill are from 2026-11-23, where the fixes change nothing. Latency is only comparable within this table.

| Scenario | Mode | Requests | Errors | Rejected on purpose | p99 | Critical OK | MTTR |
|---|---|---|---|---|---|---|---|
| Normal traffic | A, no protection | 3247 | 0.0% | 0.0% | 330 ms | 100.0% | – |
| Normal traffic | B, rules | 3245 | 0.0% | 0.0% | 330 ms | 100.0% | – |
| Normal traffic | C, rules + AI | 3245 | 0.0% | 0.0% | 320 ms | 100.0% | – |
| Traffic spike (scenario 1) | A, no protection | 6602 | 0.0% | 0.0% | 2200 ms | 100.0% | – |
| Traffic spike (scenario 1) | B, rules | 10199 | 0.0% | 50.4% | 740 ms | 100.0% | – |
| Traffic spike (scenario 1) | C, rules + AI | 10194 | 0.0% | 50.1% | 780 ms | 100.0% | – |
| app2 killed (scenario 2) | A, no protection | 3570 | 0.0% | 0.0% | 510 ms | 100.0% | never (no controller) |
| app2 killed (scenario 2) | B, rules | 3570 | 0.0% | 0.0% | 330 ms | 100.0% | 14.3 s |
| app2 killed (scenario 2) | C, rules + AI | 3570 | 0.0% | 0.0% | 360 ms | 100.0% | 14.2 s |
| app3 fails 30%, still 'healthy' | A, no protection | 3570 | 3.5% | 0.0% | 310 ms | 95.2% | – |
| app3 fails 30%, still 'healthy' | B, rules | 3570 | 1.7% | 3.3% | 330 ms | 96.9% | – |
| app3 fails 30%, still 'healthy' | C, rules + AI | 3570 | 1.1% | 2.0% | 320 ms | 97.8% | – |
| app3 +800 ms (scenario 5) | A, no protection | 3553 | 0.0% | 0.0% | 1100 ms | 100.0% | – |
| app3 +800 ms (scenario 5) | B, rules | 3570 | 0.0% | 0.0% | 1100 ms | 100.0% | – |
| app3 +800 ms (scenario 5) | C, rules + AI | 3570 | 0.0% | 0.5% | 1100 ms | 100.0% | – |
