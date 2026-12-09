# Collision spring — discarded curve elimination

기준 `ea85ec5a15775cec6fbdb750ffbe4d824bf0d967`. `boundedKineticPlan`에서 충돌이 활성화될 때 기존 `kineticPlan`은 duration만 사용되고 24-segment curve 전체가 버려진다. 특히 nonlinear RK4 및 8-entry cache lookup/eviction이 낭비된다. 충돌 eligibility와 duration을 먼저 평가하고 fallback인 경우에만 일반 curve를 구성한다. 실제 충돌 768 integration steps, 96 segments, tangent/rounding/return contract는 변경하지 않는다. NaN/undefined endpoint와 overflowing wall span을 일반 계획의 기존 정규화 경로로 우회한다. 비수치 wall은 기존처럼 fallback. 외부 코드/의존성 없음.

## 검증
격리 V8에서 finite seeded 5,000 plans, 10 경계/fallback 사례의 exact deep comparison. invalid endpoint 12개 및 overflow wall span에서 일반 계획과 동일. RED 2 fail → GREEN 3/3. 기존 motion-only HIG 7/7. 충돌 eligibility에서 nonlinear cache get/put 0회, 일반 fallback에서 각각 1회 확인. 실제 Node API 대신 대역 사용; Qt CI 미실행.

2,048 calls/표본, 5 paired AB/BA, warmup 1, Date.now ms, checksum 동일.
| workload | 기존 p50 | 개선 p50 |
|---|---:|---:|
| nonlinear collision | 440 | 389 |
| linear collision | 441 | 394 |
| no collision | 41 | 41 |

raw: nonlinear (441,383),(452,382),(440,398),(438,389),(429,391); linear (441,432),(448,379),(483,394),(429,396),(432,384); fallback (43,44),(40,41),(41,41),(41,40),(41,41). 벤치마크는 후보의 숫자 span guard 추가 전(동일한 finite 입력) 측정. 실제 GUI/FPS 아님.

```sh
git show ea85ec5a15775cec6fbdb750ffbe4d824bf0d967:companion-shell/motion.js >/tmp/motion-old.js
node --test tests/test_collision_plan.js tests/test_hig_motion.js
node tests/benchmark_collision_plan.js /tmp/motion-old.js
```

## 최종 게시 코드 재측정

위 측정 후 비수치 wall guard까지 포함한 실제 게시 commit `b39ce2084ecf8a43fc1ef6c6270aff2b64f4d44f`에서 동일한 benchmark script를 다시 실행했다. p50 nonlinear 428→387ms (1.11×), linear 449→386ms (1.16×), fallback 42→41ms. Raw: nonlinear (423,387),(435,390),(431,389),(428,380),(425,379); linear (444,408),(459,386),(449,393),(444,372),(456,384); fallback (40,41),(44,40),(42,42),(42,41),(41,40). Checksum 동일.
