# MIT Box2 사각형 포커스 클리핑

기준 `16a4d8c568bd56edc8df0052e80f53591b2b710f`. `FocusGeometry.visibleBounds`는 포커스 대상의 실제 사각형을 클리핑 조상과 순차 교차한다. 회전·기울임에는 기존 polygon clip이 필요하지만 일반 축 정렬 UI에서도 네 edge 순회 및 중간 배열이 발생한다. [three.js r180 Box2](https://github.com/mrdoob/three.js/blob/0af9729d0c143a86a1d725d6e2c3ad83301f3f34/src/math/Box2.js)의 intersect/containsBox는 양 축 min/max 교차를 제공한다. MIT 전문 및 copyright를 실제 배포 JS에 동봉. 네 꼭짓점의 정확한 축 정렬 순서, 양의 크기 및 좌표 범위를 먼저 확인하고 실제 사각형에만 적용한다. 모서리/점만 접촉한 면적은 0으로 처리하며 완전 포함이면 원본 배열을 반환한다. 회전·기울임·일반 polygon 및 비정상 수치 범위는 기존 코드 유지. Qt 변환/포커스 정책/가로 viewport clipping/48px/재질 변경 없음.

## 검증

실제 production V8 baseline/candidate, 신규 3개 회귀 RED 1 fail → GREEN 3/3, 기존 `test_focus_geometry.js` 6개 통과 (Node API 대역; 실제 Qt 아님). 50,000 seeded nested/rotated/mirrored/viewport 사례의 null 여부 및 top/bottom 허용오차 1e-8 내 일치. 축 정렬 containment cross calls 22→0. 7 AB/BA, warmup 각 1회, 표본 25,600 visibleBounds 호출, Date.now 밀리초, checksum 오차 1e-5 미만.

| 경로 | 기존 중앙값 | 후보 중앙값 |
|---|---:|---:|
| 축 정렬 | 456 ms | 236 ms |
| 회전 | 472 ms | 473 ms |

원시 쌍: 축 정렬 (453,219),(483,220),(503,222),(452,236),(456,251),(463,248),(447,241); 회전 (472,473),(472,470),(460,510),(425,464),(443,471),(501,551),(500,478). 회전 경로 median 1ms 증가, 분류 오버헤드 및 환경 변동 가능. 실제 QV4/GUI/프레임/전력 측정 아님.

```sh
git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:companion-shell/FocusGeometry.js >/tmp/focus-old.js
node --test tests/test_focus_geometry.js tests/test_focus_rect_clip.js
node tests/benchmark_focus_rect.js /tmp/focus-old.js
python3 -B tests/shell_components.py --require-runtime
```
전체 checkout DNS 불가; CI·Qt 검증 전 draft.

## main 병합 복구

2026-12-09 main `da4bce187ead90236a5bd12cf4e152bbd63aafb8`의 caret localRect / editBounds 및 기존 라이선스 고지를 보존한 병합. 현재 main의 production clipping을 oracle로 갱신하고 30,000 seeded caret rectangle (회전, 반전, 가로 clipping, 빈 caret, fallback)을 추가 비교. 신규 4/4, 최신 focus 기존 7/7, V8 대역에서 통과. 실제 Qt CI 대기.
