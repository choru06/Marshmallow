# File scanning: remove unrelated application-registry imports

Baseline: `4068742b6841770d66a9997b00be68399993202e`.

## Dependency boundary

`apps.native.files` imports `files_compat` for metadata-only compatibility hints. That module imported `apps.compat.catalog` solely for the duplicate-JSON-key hook used by explicit file execution approval. Catalog initializes registered application handling, Wine recipes, application history and launch profiles, none of which are required for file metadata classification or file execution approval. The validator itself depends only on `CompatError`, which already lives in the core module.

Move the exact existing validator body into `apps.compat.core`; retain `catalog.strict_object` as a direct alias and import from core in `files_compat`. No deferred catalog import, no new installed file, no duplicate implementation, no change to error text, exception type or approval semantics.

Static inspection of the baseline import chain identifies four unnecessary modules on the normal directory-scanning import path: catalog, recipes, experience, launch_profile (approximately 1,160 source lines altogether). The shared core/setup/prefix/inventory dependencies remain unchanged. A fresh interpreter regression tests that all four are absent on normal scanner import and verifies the alias, nested duplicate detection, Unicode keys and escaped-key collisions. Local CPython validation exercised the unchanged validator body with these five payload patterns. Full graph regression and import timing require the complete repository; direct clone is blocked in the current local environment.

## Reproduction

`python apps/native/tests/benchmark_files_import_graph.py /path/to/baseline /path/to/candidate`

101 alternating fresh interpreter pairs after three warmup pairs, actual import latency and module graphs; raw timings and nearest-rank p50/p95/p99. This is process-local import work with OS caches available, not Qt readiness or cold storage. No measured speedup claimed until the complete-tree benchmark has run.
