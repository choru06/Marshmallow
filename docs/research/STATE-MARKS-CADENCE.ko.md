# State Marks cadence diagnosis

Historical #1403 run 48212798741 artifact 16248365624, exact baseline 8c1df618 / feature ea44557e. Downloaded and analyzed all four timing.json reports. Each has 18 trials, 210 swaps, 192 intervals. The 12 intervals >=30ms in each report occur only as the final observed interval of their respective trials.

| appearance | revision | all P95 | nonfinal P95 | final P95 | >=30ms nonfinal/final |
|---|---|---:|---:|---:|---:|
| light | baseline | 40.4076 | 20.3665 | 50.6823 | 0/12 |
| light | feature | 40.4409 | 20.3831 | 50.6334 | 0/12 |
| dark | baseline | 40.4433 | 20.4403 | 50.7543 | 0/12 |
| dark | feature | 50.6102 | 20.4621 | 50.8817 | 0/12 |

Units ms. No frame samples discarded. The dark all-P95 delta reflects 40/50ms final interval distribution, not a measured sustained rendering slowdown. It does not prove those gaps are idle or harmless. A frame callback measures cadence, not GPU cost.

The new pure analyzer validates complete positive finite frame records, matching trial order/runtime, counts and publishes all/nonfinal/final explicitly. The new workflow pins original base, exact feature and the already successful corrected fixture 3bf39783 from #1403. It measures both qWait and a precise Qt event loop in balanced A/B/B/A order, 12 actual clicks each block per appearance/revision, captures per-frame timestamps and actual paintedIndex change traces and checks final target. No production code modification, no claims about GPU or causality before results. Existing #1440 is a separate production animation change and is intentionally not mixed into the historical diagnosis.
