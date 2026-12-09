# Native startup paired readiness: fresh and primed private profiles

Base 89803b18d0a8aba6cf74be668e802a0a3b59988d. The existing #1405 harness uses the real Calculator and Files UI and checks root, first frame, data, ready frame, actual input and confirmed input frame. It measured only fresh process/fresh profile and its existing CI runs one sample. Preserve that default. Add a separate primed cohort: an independently created private profile per measured sample, one fully verified prime launch, then a new process in that same profile; retain prime records separately. A failed prime cannot produce a valid measured sample. Both modes use OS page caches as-is; neither claims cold boot, physical GPU/Wayland presentation or warm in-process reopen. Do not compare different matrix machines across modes; A/B within each cell shares a runner, runtime and fixture.

```sh
python3 -B tests/benchmark_native_startup.py --baseline /path/base --candidate /path/new --runs 100 --profile-mode fresh
python3 -B tests/benchmark_native_startup.py --baseline /path/base --candidate /path/new --runs 100 --profile-mode primed
```

The harness keeps raw observations and per-phase p50/p95/p99, and explicit same-phase speedup; p99 stays null below 100 observations. Existing endpoint verification and clean tracked revisions remain required. Record environment and mode. The opt-in paired workflow runs only on harness-related PRs and manual dispatch, with separate Calculator/Files and fresh/primed cells and raw artifacts. No thresholds inferred from noisy hosted CI. It does not cover photo association, native compositor, shell pages, GPU or physical input; those require additional real endpoints and dedicated hardware.

Verification: three new helper regression tests passed locally against extracted candidate functions with actual temporary file creation and isolated-environment dependency fixture; no Qt runtime was available locally. Workflow and full product measurements pending; this PR is instrumentation, not a measured speedup.
