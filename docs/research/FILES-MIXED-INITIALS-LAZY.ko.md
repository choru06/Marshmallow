# Mixed Korean initial search: bounded lazy projection

Base e60c94c1b8360dc230b7b76b3038a2bd58fc63e9. Existing initial index projects every file name even when an ordinary term excludes almost all rows. Evaluate literal AND terms first, then project only required names into a tab-local lazy dict. First pure-initial search retains the original eager index; widening from mixed to pure fills only missing entries and converts to an ordinary dict. Snapshot replacement invalidates the same caches; equal rows may reuse projections but retain new approval identities. No persistent cache or changed matching, order, limits, hidden/filter or file-operation validation.

## Evidence
CPython 3.13.5, exact remote slices copied into isolated modules: common FNV-1a d0ea28e9, search 54d97ec8 -> a3c12ce1, BrowserTab e707e659 -> c7f04a0a. No Qt or filesystem scanning in timings. Initial candidate: 59,616 differential sequential search/filter/order cases matched baseline/direct results; after adding promotion, final candidate 9,696 additional comparisons and 3/3 new regressions passed. 5,000 rows (50 rare matches): first projection 5,000 -> 50; subsequent narrowing adds 0. Fresh tab per sequence, 5 warmups, 101 AB/BA warm samples, perf_counter_ns. Final timings (ms per sequence):
| workload | baseline p50/p95/p99 | candidate p50/p95/p99 |
|---|---|---|
| selective mixed | 17.2434/23.5582/25.9333 | 2.5676/3.9278/6.3219 |
| missing mixed | 17.1248/20.1053/21.1201 | 2.5188/3.1691/3.9199 |
| pure | 17.1495/20.5767/24.6892 | 17.0322/19.9226/20.8052 |
| broad mixed | 17.6011/23.1259/25.7497 | 9.0699/12.6377/21.6876 |
| mixed then pure then mixed | 21.0366/28.9475/47.1055 | 21.5621/25.3094/29.6967 |
| literal then mixed | 18.0394/25.4508/35.3880 | 3.3803/4.3000/6.7517 |

Mixed then pure p50 ~2.5% slower; unpromoted candidate was ~8% slower and rejected. Selective mixed p50 6.72x. Exact output checks included each sample; no end-to-end app/OS cold-cache latency claim. Full checkout unavailable locally, full CI pending. Reproduction script uses two complete checkout subprocesses to avoid dependency drift; the local measurement used same-process isolated source slices, so timings are not interchangeable.
