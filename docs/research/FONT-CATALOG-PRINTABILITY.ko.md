# Font catalogue Unicode validation without Python per-character iteration

Base e60c94c1b8360dc230b7b76b3038a2bd58fc63e9. The existing valid_name accepts only exact str, length 1..256, every character printable. Python str.isprintable on nonempty text is exactly the same predicate; retain the strict type/length guards, use the C-level whole-string operation, no per-character generator. No change to accepted families, NFC/casefold ordering, exact names, deduplication, 4096 family cap, private-family checks, favorites, styles, glyph coverage or rendering. This affects the synchronous catalogue preparation before FontsHost emits its first list. No persistent cache.

Local CPython 3.13.5; exact source slice from MAX_FAMILIES through FontSearchIndex, FNV-1a 0867abf5 -> 0811012d. 1,134,121 exact predicate comparisons (all 1,114,112 code points, 20,000 seeded mixed strings, 9 boundary/type cases). Actual installed Fontconfig family names plus synthetic capacity/long/invalid cases; 5 warmup pairs and 101 AB/BA samples with perf_counter_ns, every catalog output matched baseline. ms per catalog (not font enumeration or GUI):
| names | baseline p50/p95/p99 | candidate p50/p95/p99 |
|---|---|---|
| 1818 actual Fontconfig names | 2.3041/2.8512/3.3427 | 1.0345/1.2986/1.6757 |
| 4096 capacity names | 6.1441/7.3338/8.0262 | 2.9121/3.5516/4.0224 |
| 4096 long Korean names | 36.6537/42.1358/42.9944 | 12.3221/14.7499/15.4689 |
| 4601 mixed invalid/duplicates | 7.4185/8.5505/10.1373 | 3.3503/4.0966/4.7294 |

Actual metadata fixture p50 2.23x, capacity 2.11x. Does not measure QFontDatabase enumeration, SQLite, Qt startup, rendering or OS cold cache. New independent oracle regressions and reproduction script included; full CI pending. Separate from QML sample visibility PR #1932.
