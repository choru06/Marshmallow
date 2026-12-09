# Mixed insertion/reorder planner

Base 91080aca64e8e56641834fd1c80b22386376eee2. ListSync.syncKeyed is shared by shell keyed lists, including Windows.qml, to retain existing delegate identities. #1253 added the Fenwick rank index only when at least 2,048 survivors move; #1422 handles order-preserving edits. When the relative order changes even slightly, thousands of disjoint insertions otherwise require thousands of repeated array position searches and shifts. Count new-key runs during the existing LIS pass and use the existing rank index for >=4,096 survivors and >=2,048 insertion runs. A single long insertion run, small lists, ordered edits and non-string keys preserve the old path. Exact step order, LIS tie-breaking, batched Qt notifications and row identity are unchanged. No additional persistent state.

## Isolated measured evidence

V8 source evaluated directly from GitHub, FNV-1a (UTF-16) 0da36c88 -> 02539da7. 100 randomized mixed edit cases (1,024–8,192 keys, removals, duplicate inputs, rotation and interspersed inserts) yielded byte-identical serialized step lists. Six deterministic fixture step lists also matched. 101 alternating pairs after four warmup pairs, Date.now (1ms resolution; batch means, not physical UI). Each sample contains the listed number of plans.

| Fixture | Batch | Baseline p50/p95/p99 ms | Candidate p50/p95/p99 ms |
|---|---:|---|---|
| 4096 interleaved | 2 | 14 / 15.5 / 17 | 7 / 8.5 / 10 |
| 8192 interleaved | 1 | 265 / 285 / 295 | 14 / 17 / 19 |
| 4096 single run | 5 | 3.2 / 3.6 / 3.8 | 3.2 / 3.6 / 4 |
| 4096 one move | 10 | 2.1 / 2.3 / 3.1 | 2.1 / 2.3 / 2.8 |
| 128 reverse | 100 | .09 / .11 / .13 | .09 / .11 / .13 |
| 4096 reverse | 3 | 7 / 8 / 9 | 7 / 8.33 / 9.33 |

Extreme 8192 timings are sensitive to allocation/GC and are not evidence of normal window-list latency. No full Qt/Wayland measurements, no end-to-end startup gain claim. A reproducible Node high-resolution benchmark and index-search/identity regression were added; actual Node CI pending. Updated previous forced-dense benchmark hook to match the new condition.
