# Native loading: bounded contrast work

Base: `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. The production AppHost._snapshot path resolves the accessible palette and material opacity for window, card and controlSurface before QML engine.load. Previous #373/#649 already reuse sRGB conversions; #1529 concerns shell palette search. #1534 touches host.py, not this core.py change.

* For background repair only, the fixed extreme ink and monotone RGB interpolation imply nondecreasing contrast. Binary search finds exactly the original first acceptable integer step (at most 8 checks after the initial color). Text and pressed tone scans remain sequential because arbitrary contrast predicates are not generally monotone.
* For canonical RGB and bounded ordinary ink lists, compute ink luminance once and evaluate the rounded endpoint channels directly; keep the existing sum order and division, no approximations or changed alpha steps. Noncanonical/iterable inputs retain the old path. No persistent cache, dependency or visual/motion change.

## Evidence

CPython 3.13.5, exact extracted production code verified against remote FNV-1a (palette helpers efeacf78→941613c1, opacity 2396ded5→3e32df6d). 4,000 randomized palette cases (including invalid minimum) and 12,768 opacity cases matched baseline, including grayscale boundaries. New regression in existing test_core.py covers first acceptable step, scalar reference and iterator fallback. Full repository/Qt execution unavailable.

Paired alternating warm CPU samples (101 each; four warmup pairs), one palette + three material calculations per sample, milliseconds:

| Fixture | baseline p50 / p95 / p99 | candidate p50 / p95 / p99 |
|---|---|---|
| Synthetic custom high contrast | 1.49527 / 2.01382 / 2.52409 | 1.12854 / 1.51492 / 1.99570 |
| Synthetic ordinary light | 0.13812 / 0.16397 / 0.27188 | 0.08140 / 0.10367 / 0.11853 |

These are isolated CPU operations, not native app startup or physical presentation. Fresh-process experiment timed out and is not reported. No cold/warm end-to-end claim or 100x claim. Run native core tests and revision-matched tests/benchmark_native_startup.py --baseline ... --candidate ... --runs 100 on a Qt-equipped machine before marking ready. Actual Wayland/GPU/input remains a separate gate.
