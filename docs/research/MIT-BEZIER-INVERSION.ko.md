# MIT 모션 기술 도입 — 검증된 Bézier 역산

기준: `16a4d8c568bd56edc8df0052e80f53591b2b710f` (2026-12-09). 대상: `MotionTransition.qml`의 ordinary retarget velocity에 쓰이는 `motion.js:splineSlope`. 매 프레임 렌더링이나 gesture solver 전체의 교체가 아니다.

## 공개 소스 비교

| 후보 | 직접 확인한 소스/라이선스 | 판정 |
| --- | --- | --- |
| [gre/bezier-easing v2.1.0](https://github.com/gre/bezier-easing/tree/b9f7a8b623c00ecdbf304c2d542adfa9e5c63872) | `src/index.js`, `LICENSE`: MIT. Horner polynomial, Newton iteration, sampled guess and subdivision | 채택: 역산 수식·Newton 단계만 변형. CSS y값의 허용오차를 velocity에 그대로 적용하지 않음 |
| [Motion](https://github.com/motiondivision/motion) | `packages/motion-dom/src/animation/generators/spring.ts`, `LICENSE.md`: MIT. 감쇠비별 analytic spring, rest thresholds, duration fitting | 검토: 기존 mechanicalCurve의 비선형 탄성·recipe와 직접 호환하지 않으므로 이번 교체 제외 |
| [fuzzysort](https://github.com/farzher/fuzzysort) | `fuzzysort.js`, `LICENSE`: MIT. bitflag prefilter, prepared target, bounded heap | 검토: 기존 LauncherLogic의 초성·두벌식·정렬 tier와 검색 결과가 달라질 수 있어 별도 relevance corpus 필요 |
| [Qaterial](https://github.com/OlivierLDff/Qaterial) | `CMakeLists.txt` MIT header, Qt 모듈 빌드·폰트·아이콘 옵션 | 보류: 공통 MallowKit/Quickshell token·빌드 경계 유지, 전체 배포 라이선스 검증 미완료 |
| [simplify-js](https://github.com/mourner/simplify-js/tree/0777f8ac6f81b15239a4dc80b6d83f956b1b7110) | `simplify.js`, `LICENSE`: BSD-2-Clause, radial distance + recursive Douglas–Peucker | 제외: MIT 한정 조건 및 시간/velocity 정보 보존 필요 |

위 표의 미채택 코드는 이식하지 않았다. 채택 upstream은 tag v2.1.0의 annotated tag object를 해소한 commit `b9f7a8b623c00ecdbf304c2d542adfa9e5c63872`에서 코드와 MIT 전문을 다시 확인했다. 전문은 실제 배포되는 motion.js에 포함한다. 출처는 THIRD_PARTY.md에도 기록한다.

## 정확성 및 비용

기존 32회 dyadic bisection의 반환 parameter와 이후 clamp/derivative를 보존한다. X 구간이 [0,1], 폭 >= .01, 연속 제어점 차이가 폭의 5% 이상인 경우에만 6회 이하 Newton 시도를 한다. 따라서 최소 dx/dt는 .0015 이상이고 인접 2^-32 격자점에서 X 차이는 최소 약 3.49e-13 (double 반올림 규모보다 충분히 큼). 원래 Bernstein 평가로 양쪽 경계에서 strict < / >= 를 검증해 원래의 격자 셀과 tie rule을 보존한다. 셀 증명이 실패하면 원래 32회 bisection으로 복귀한다. 표본 테이블·외부 패키지·새 캐시·설치 구조 변경 없음. 퇴화/역순/좁은 구간 및 phase 정책 유지. 최악 비용은 제한된 Newton 시도와 기존 bisection의 합이므로 모든 곡선에서 개선된다는 뜻은 아니다.

## 실제 격리 검증

GitHub에서 가져온 production JS 전체를 V8 new Function으로 평가했다. 4,609 curves × 20 phase = 92,180 slope 비교가 Object.is 기준 모두 동일. 일반 곡선에서 Bernstein 호출 32→2, flat X 32 유지. 7 paired A/B, AB/BA 교대, 각 경로 한 차례 warmup, Date.now() ms. 합계 checksum 동일.

| 합성 경로 | 호출/표본 | 기존 중앙값 ms | 후보 중앙값 ms | 비율 |
| --- | ---: | ---: | ---: | ---: |
| multi-segment | 36,060 | 202 | 58 | 3.48× |
| mixed cubic | 60,000 | 329 | 184 | 1.79× |

원시 쌍 (기존,후보): multi (202,78),(214,59),(196,55),(203,56),(195,61),(191,58),(218,58); mixed (325,184),(334,182),(329,184),(324,187),(329,195),(334,195),(333,180). 이는 격리 V8 산술 경로이며 Qt QV4, GPU, 전체 UI, 프레임률 또는 배터리 결과가 아니다. Date.now 해상도 한계가 있어 절대 시간 대신 묶음 비교.

```sh
git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:companion-shell/motion.js >/tmp/motion-old.js
node --test tests/test_spline_inversion.js
node tests/benchmark_spline_inversion.js /tmp/motion-old.js
node --test tests/test_*.js
python3 -B tests/shell_components.py --require-runtime
```

Git checkout DNS 실패로 전체 Node/Qt 검사는 이 환경에서 미실행. CI 및 실제 QV4/Wayland 검증 전 병합 금지.
