# MIT Ray projection — 세그먼트 contact clipping

기준 `16a4d8c568bd56edc8df0052e80f53591b2b710f`. [three.js Ray.intersectSphere](https://github.com/mrdoob/three.js/blob/0af9729d0c143a86a1d725d6e2c3ad83301f3f34/src/math/Ray.js)의 MIT 투영식(tca, d², 양의 exit root)을 2D 비정규화 ray 및 rounded rectangle에 맞게 변형. 기존 capsuleFits의 보수적 rounded contour, touch offset, 축 clamp, area/stretch fit, 12단계 이분 탐색의 1/4096 양자화는 변경하지 않는다. endpoint의 active branch로 root를 추정한 뒤 원본 predicate로 인접 cell 양 끝을 검증한다. 원점이 적합하지 않거나 추정이 실패하면 원래 solver를 그대로 실행. 기존 paint/hit-plane/RTL/키보드/접근성/색상 정책 변경 없음. MIT 전문과 원본 고지 동봉, 외부 의존성 0.

## 검증

실제 baseline/candidate JS, seed 120,000 + grid 243,000 = 363,000 contact poses 동일(4개 반환값 비교), extreme finite fixture 108개 및 기존 test_segment_geometry 5개 통과. 신규 RED 1 fail → GREEN 3/3. 대표 corner predicate 15→6회. V8 Node API 대역, 실제 Qt/QV4와 전체 Node CI 미실행.

5회 AB/BA(경로당 warmup 1회), 120,000 calls/표본, Date.now ms:
|경로|baseline p50|candidate p50|배율|
|---|---:|---:|---:|
|corner contact|789|511|1.54×|
|mixed geometry|844|619|1.36×|

원시 쌍: corner (789,487),(846,523),(730,511),(799,442),(771,543); mixed (851,647),(844,566),(854,619),(824,634),(805,592). 결과 checksum 동일. 순수 JS 산술 시간이며 실제 GPU/FPS, 터치 지연 또는 전력 수치가 아니다. DNS 제한으로 전체 checkout 미실행.

```sh
git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:companion-shell/SegmentGeometry.js >/tmp/segment-old.js
node --test tests/test_segment_ray.js tests/test_segment_geometry.js
node tests/benchmark_segment_ray.js /tmp/segment-old.js
```
