# Crystal decoration — immutable seed reuse

기준 `ea85ec5a15775cec6fbdb750ffbe4d824bf0d967`. 기존 `CrystalFinish.buildCrystals`는 크기·반경이 달라져 geometry LRU miss가 발생할 때마다 같은 hash 5개와 facet 삼각함수 2개를 계산한다. 위치만 geometry-dependent이고, jitter·size·inset·angle·light·basis는 finish/side/index에 의해 완전히 결정된다. 2×4×28=224개까지의 lazy private seed table로 분리한다. 공개 crystal 객체는 매번 새로 생성되며 seed 레코드를 노출하지 않는다. 기존 32개 immutable paint plan LRU, exact Float64 좌표, facet/round 순서, geometry invalidation을 보존한다. 외부 코드/의존성 추가 없음.

## 검증
V8에서 원본과 후보의 1,152 grid + 5,000 seeded random geometry, 전체 paint buffer 및 crystal 객체 exact 비교. 224개 seed 상한, 32개 plan LRU, mutable public result isolation 확인. 기존 crystal finish 4/4, crystal plan 3/3(실제 MaterialDecoration.qml paint 함수의 연산 순서 포함), 신규 3/3. 원본은 seed 작업 제거와 seed 상한 검증 실패. Node API 대역에서 본문 실행, 실제 Qt/Canvas/GPU 미검증.

32,000 calls/표본, 5 paired AB/BA, warmup 1, Date.now ms, checksum 일치:
| workload | 기존 p50 | 개선 p50 |
|---|---:|---:|
| 128 resize geometries | 2253 | 1085 |
| 128 mixed finish/detail | 1846 | 893 |
| 8 stable geometries | 23 | 23 |

raw: resize (2316,1099),(2253,1075),(2183,1050),(2243,1085),(2266,1111); mixed (1867,893),(1801,893),(1846,945),(1942,875),(1828,898); stable (24,26),(23,25),(23,23),(25,22),(22,21). Steady-state JS geometry construction only. Initial seed allocation adds bounded memory; QV4 heap and first-frame cost not measured.

```sh
git show ea85ec5a15775cec6fbdb750ffbe4d824bf0d967:companion-shell/CrystalFinish.js >/tmp/crystal-old.js
node --test tests/test_crystal_seeds.js tests/test_crystal_finish.js tests/test_crystal_plan.js
node tests/benchmark_crystal_seeds.js /tmp/crystal-old.js
```
