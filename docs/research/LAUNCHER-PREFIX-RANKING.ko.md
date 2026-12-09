# Launcher incremental literal ranking

Base `8c1df618aee53ad01af8330087ff28e29db6db86`. `createRanker` caches the last 16 exact queries, but each unique prefix scans the full catalog. Keep only the direct matching records of one nonempty normalized ASCII alphanumeric word, for catalogs >=256. On longer prefix and unchanged category, use the preceding direct subset. Direct exact/prefix or single-word substring matching is monotone under suffix addition; ASCII word has no Korean initial/key-layout path. Crucially never narrow using recovered output; `recoverNameForms`, `recoverKoreanApps`, `recoverApps` always get full original index. Backspace/non-prefix/category/multiword/IME changes take full path. Existing exact LRU and catalog replacement lifecycle preserved. One extra array of references bounded by current catalog size, no persistent index.

## Measured V8
Executed the actual repository LauncherLogic.js (47,932 JS characters) and exact candidate (48,931) in isolated V8, 5,005 apps, 1,376 differential comparisons (mixed normalization, Korean, recovery, category, random edits). All equal. 25 fresh rankers × 7 unique query steps, 7 measured rounds after warmup, Date.now() ms:
| case | baseline median | candidate median |
|---|---:|---:|
| selective | 249 | 74 |
| broad | 229 | 219 |
| no match | 574 | 354 |
Raw baseline/candidate:
- selective [260,251,247,248,247,261,249] / [74,74,73,75,74,85,82]
- broad [212,225,235,229,226,238,232] / [207,221,218,233,227,219,209]
- miss [555,580,543,574,589,573,581] / [339,341,364,354,360,348,354]

Actual search logic, synthetic catalog, not Qt input-to-frame latency. Includes ranker creation but excludes index construction equally. Broad queries have little benefit, not claimed universal. Reproduction: git show 8c1df618aee53ad01af8330087ff28e29db6db86:companion-shell/LauncherLogic.js > /tmp/launcher-base.js; node tests/benchmark_launcher_prefix.js /tmp/launcher-base.js. Regressions appended to existing tests/test_launcher_logic.js (tierOf call counts and output equality). Existing app catalog cache PRs can integrate the previous-direct state with their separate LRUs. Draft until Qt/CI.
