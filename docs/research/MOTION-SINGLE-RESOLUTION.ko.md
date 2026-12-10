# Synchronous motion resolution: stable inputs and authored curves

Base 4b3b9bbfd13fa006c166804aba5b97acb65d2b2f. Config binds six resolved channel profiles, and native AppHost also resolves controls/sheet. resolve repeatedly reads the QML var motionOverrides (often crossing QObject/JS boundary), and computes each custom/keyframe/timeline master geometry three times for enter/release/settle. Read the current inputs once per synchronous resolution, retain short-circuit motionEnabled/fades and legacy travel fallback, and compute the master authored curve once. Independent per-role arrays remain independent, and per-axis tracks are still fully resolved. No persistent cache, deferred work, removed curves, changed timing, quality or reduced-motion behavior. Stable settings during one synchronous call are assumed (the existing QML property contract).

## Local evidence

Exact full production JS from GitHub executed in V8, UTF-16 FNV-1a adc5d6a5 -> 32648953. 12,642 seeded channel/options comparisons including all curve choices, invalid types/numbers, reduced/disabled/zero motion, per-axis timing, legacy travel and unknown channel returned identical serialized resolved profiles. Existing first seven pure HIG tests + two new regressions passed (108,587 assertion calls including RED runs); baseline new tests fail on 174 vs 1 getter reads and 3 vs 1 custom curve builds. Instrumented full independent timeline sheet: 448 -> 1 motionOverrides getter reads; 8 -> 6 timelineCurve calls (5 distinct tracks still computed), independent role arrays preserved. Actual QML boundary cost not measured.

101 AB/BA pairs after 6 warmup pairs, each sample average of 25 iterations of six channel resolves. Date.now 1ms batch resolution. Warm V8 CPU only:
| fixture | baseline p50/p95/p99 ms | candidate p50/p95/p99 ms |
|---|---|---|
| default plain | .12/.16/.16 | .12/.16/.16 |
| timeline plain | .64/.68/.68 | .48/.48/.52 |
| timeline getter (returns a fresh object) | .72/.80/.88 | .48/.52/.52 |

The getter fixture models repeated access, not a measurement of actual QML QObject marshalling. No Qt, physical startup, frame timing or OS cold-cache claim. Reproducible Node benchmark and regressions included; full CI pending.
