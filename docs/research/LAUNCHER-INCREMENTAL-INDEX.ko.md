# Launcher current-generation index rebuild

Base 4068742b6841770d66a9997b00be68399993202e. LauncherCatalog is the per-engine singleton introduced by #358/#517; its binding rebuilds every derived search field whenever DesktopEntries or metadata changes. #750/#1040/#1582/#1394 optimize different normalization/ranking paths. Reuse previous normalized derivatives when exact normalized name/search are unchanged, while still observing every live name, generic name, keywords, category and visibility field. Always use current entries/categories, return a new sorted array and create a new ranker (old LRU does not survive). No persistence, locale shortcut or lazy first-search work. Cache only one current map (same records already in the published index), at 256–4096 input apps; outside this range discard it and take the old path. All cached generations therefore share the same mask/recovery mode. Removed apps are not retained in the builder.

## Evidence

V8 evaluated the full production files fetched at the fixed revision. UTF-16 FNV-1a d4ffedb8 -> bb85d362 (tested code), 666b8533 (comment clarification only). 63 catalog transitions at 0/128/255/256/257/512/1500/4096/4097 apps, 9 queries per transition, record values, order and current entry identity matched. Included replaced wrappers, changes to keywords and category, visibility, special ID, reversal and removal. Existing tests plus one added regression executed in the same V8 isolate using strict assertion and mutable export adapter, 68/68 passed (not full Node/Qt test runner). Original lacks builder, new regression fails on baseline.

101 alternating pairs, each sample one index build; new builder each first-index sample, prime outside timing for one-change and all-change; Date.now 1ms resolution. Synthetic multilingual metadata, not physical UI or system cold/warm:
| Count / phase | baseline p50/p95/p99 ms | candidate p50/p95/p99 ms |
|---|---|---|
| 512 first index | 7 / 9 / 10 | 8 / 10 / 11 |
| 512 one change | 7 / 8 / 9 | 2 / 2 / 3 |
| 512 all change | 8 / 10 / 16 | 8 / 11 / 15 |
| 1500 first index | 22 / 26 / 30 | 22 / 26 / 26 |
| 1500 one change | 21 / 23 / 25 | 5 / 6 / 6 |
| 1500 all change | 25 / 30 / 39 | 26 / 29 / 31 |

First build has bounded map overhead (512 fixture ~1ms median, 1500 unchanged); all-change workload can also cost slightly more. Gain is for sparse catalogue changes, not the original login loading time. Reproducible Node benchmark included. Qt binding/real DesktopEntries integration and readiness timings unverified; Draft pending actual CI. No end-to-end claim.
