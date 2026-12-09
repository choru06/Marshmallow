# Photo association launch: selected payload only

Base 89803b18d0a8aba6cf74be668e802a0a3b59988d. #1371 added the fast path for one bare app ID; the shared launcher still registers Photos with `photos -- %f`. Local absolute path opens therefore constructed the complete argparse CLI, checked every installed app and loaded core before _run. The new path accepts only the exact registered shape and a slash-prefixed path. No path normalization, image decoding, application options, installation guard or QML changes. Missing/non-regular Photos payloads still fall back to the normal parser and fail closed; explicit flags and other invocation shapes still use argparse.

## Evidence
CPython 3.13.5; exact extracted _main_locked function FNV-1a 0407e8be→3c9bc69f (UTF-16 code units); local fixture with all 18 catalog IDs and actual regular-file lstat checks using the same App.files/is_available bodies. The core FLAVOURS import is replaced with the identical tuple and _run returns its arguments: this is **CLI preparation only**, not import or Qt startup timing. 1,011 deterministic Unicode, whitespace, absolute path and flag-like filename comparisons matched. 101 paired alternating samples after 5 warmup pairs:
- baseline p50/p95/p99 0.440366 / 0.701341 / 0.895210 ms
- candidate p50/p95/p99 0.020355 / 0.033298 / 0.052250 ms
- selected payload checks 18→1 (all installed), 23→1 underlying lstat calls (pending companion files included).
- p50 about 21.6x on this preparation fixture. No measured end-to-end app opening gain, cold filesystem or Qt readiness result.
Added existing native launch test regressions; full repository CI and actual file association/Qt startup need validation. Draft until verified.
