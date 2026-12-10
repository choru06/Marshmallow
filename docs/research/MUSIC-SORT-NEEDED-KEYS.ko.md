# Music library: normalize only meaningful tie-breakers

Base 691d0c89f7e279f2bb720123eda46a503e0ee50a. MusicLibrary.rows validates every bounded SQLite row before sorting. Existing sort normalizes artist/album/title/path for every row. Direct tuple and in-place sort remove temporary generator/list; sample 32 rows only for libraries >=128. For long Unicode paths, stable sort by three metadata keys first and normalize path only within equal-key groups. Reuse exact artist/album keys within this one bounded read; ordinary repeated Unicode metadata may use the same ephemeral cache. No data, order, validation, schema, artwork or filesystem identity change; no private metadata retained beyond call. Stable tie order matches original even for canonically equivalent paths.

Local CPython 3.13.5 actual temporary SQLite files, shipped SCHEMA/_TRACK_METADATA/rows and unchanged search_key/storage-check bodies (constructor isolated); FNV-1a 814b4d26 → 323178d9. 180 seeded dataset comparisons at boundary sizes and canonical ties, external metadata update, corrupt row rejection (182 checks); instrumentation on 1,000 unique titles in long paths: 4,000→1,070 normalization calls, path 1,000→0. Final adaptive candidate 101 AB/BA pairs, 4 warmups, actual SQLite rows() including query/materialization/storage checks; ms:
| Fixture | baseline p50/p95/p99 | candidate |
|---|---|---|
| 1000 repeated ASCII | 7.378/10.601/12.566 | 6.775/9.881/15.904 |
| 1000 unique ASCII | 9.963/19.012/20.046 | 9.421/16.024/19.628 |
| 1000 unique Unicode | 20.766/37.411/44.094 | 20.421/35.997/44.960 |
| 1000 long paths | 28.015/33.706/39.843 | 13.286/16.946/20.845 |
| 1000 tied metadata | 8.046/10.775/12.707 | 6.260/8.959/9.707 |
| 1000 repeated Unicode | 20.616/28.329/33.010 | 10.714/15.258/18.727 |
| 32 ASCII | .138/.302/.544 | .125/.382/.612 |
| 32 long paths | .561/2.004/2.627 | .596/2.108/3.103 |

Long paths median 2.11x, repeated Unicode 1.92x. Small long-path fixture and some tails regress; actual absolute effects are sub-ms on small data, but cannot claim universal win. Ungated cache/group alternatives were slower on unique metadata; rejected. No OS cold cache, UI or startup claim. Reproducible complete MusicLibrary benchmark, 3 production regression methods added, full Qt/multimedia CI pending.