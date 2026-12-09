# ZIP plan: reuse already verified exact ancestor paths

Base 4b3b9bbfd13fa006c166804aba5b97acb65d2b2f. The common extraction plan is called by ZIP catalogue inspection, CRC verification and extraction. It previously rebuilt, hashed and compared all prefix tuples even after exactly the same directory and all its ancestors had passed validation. For depth >=3, lookup the complete normalized parent once; skip ancestor loops only if its exact original tuple and directory type match. On a miss, retain the original ordered checks (including type/Unicode collisions and count errors). Parent prefixes cannot be removed or changed during a successful plan. No new cache, no deferred validation, no relaxation of size, encryption, path component, cancellation or local-header/CRC checks. Flat and two-component entries use the original loop.

## Local verification

Linux/CPython 3.13.5. Extracted unchanged production _component/_parts FNV-1a bb794c96, _extract_plan fa341c66 → 32976310. 12,000 seeded generated ZipInfo sequences biased towards common parents, conflict injection, duplicates, type/flag/size/count faults, and 15 actual ZIP archives (including 4,997/4,998/4,999/5,000 files with implicit ancestor count) returned exactly identical plans or exception type/message. Uses actual zipfile; only the surrounding module imports are replaced with the original constants and check_cancel. Local measured only planning on already loaded ZipInfo lists, no compression, disk or GUI. 5 warmups, 101 alternating A/B samples per case (ms):
| 4,000 entries | baseline p50/p95/p99 | candidate p50/p95/p99 |
|---|---|---|
| 12 deep common ancestors | 43.562 / 54.088 / 86.506 | 23.583 / 28.873 / 65.600 |
| 40 interleaved parents | 19.718 / 23.780 / 62.631 | 16.690 / 18.612 / 65.020 |
| flat | 11.741 / 16.397 / 58.903 | 11.910 / 16.871 / 50.293 |
| shallow | 15.078 / 18.009 / 59.383 | 15.202 / 18.444 / 59.204 |

Deep p50 1.85x; shallow/flat <1.5% slower median, mixed p99 ~3.8% higher; tails include GC/environment noise. No end-to-end/OS cold-cache claim. New regressions in existing suite. Updated existing benchmark to use valid stored ZipInfo fixture sizes (previous synthetic nonempty files had inconsistent compressed size after stored-size validation was added) and representative deep/interleaved/shallow cases. Full checkout/Qt CI pending.
