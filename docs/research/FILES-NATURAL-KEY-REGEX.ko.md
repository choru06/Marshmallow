# File natural sort regex reuse

Base cd6e95371edb592c25500a3e45a91b89a428ec21. The scan sorts up to 5,000 rows, and _name_key also serves unordered snapshot sorting. Bind the fixed ASCII digit regex at module initialization instead of repeatedly dispatching re.split and its pattern cache. Exact tuple shape, leading-zero tie-break, Unicode NFC/casefold, arbitrarily long numeric runs, original name and directory ordering unchanged. No persistent name cache.

## Local evidence
CPython 3.13.5 Linux; actual production _key through _scan_once extracted, FNV-1a 2c90432e -> fc31f6af; unchanged helper bodies/constants in isolated fixture. 30,006 exact key comparisons, real directory snapshots equal, corrected scan consistency test 5/5. 101 alternating warm pairs with 4 warmups, actual perf_counter_ns, 5,000 names or entries (ms):
| fixture | baseline p50/p95/p99 | candidate p50/p95/p99 |
|---|---|---|
| plain | 8.1465/10.6464/54.2585 | 6.7048/9.3779/11.1455 |
| numeric | 13.4263/55.7884/62.1105 | 11.6739/53.4242/58.0554 |
| mixed | 10.5567/11.4122/11.4870 | 9.0490/10.1608/58.8511 |
| actual mixed directory | 42.7055/66.9241/96.9662 | 41.5473/51.0310/59.7967 |

Mixed sort p99 worsened; GC/environment tails are substantial. Separate 201-sample three-way cyclic experiment on mixed names: baseline 10.272/11.977/15.247 ms, compile-only 8.627/9.599/10.726 ms, compile+no-digit branch 8.484/12.293/59.466 ms. Gen2 collections 0/0/8 respectively. Rejected no-digit branch to avoid repeatable GC tail issue. Compile-only full directory median decrease ~2.7%, not a large or guaranteed UI improvement. No cold cache, physical rendering or user-ready timing. Added reproducible benchmark and independent reference regression; full repository CI pending.