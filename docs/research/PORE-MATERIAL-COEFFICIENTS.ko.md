# 미세 기공의 고정 material-space 계수 재사용

기준 `e60c94c1b8360dc230b7b76b3038a2bd58fc63e9`. MaterialDecoration.qml의 marshmallow grain paint는 네 방향 Edge.porePlan을 호출한다. 기존 porePlan은 실제 크기와 무관한 역진 이진 소수, 해시, jitter, depth/width/height/softness를 반복 계산했다. 기존 MIT 프로젝트의 CrystalFinish.js seedValue 방식과 비교: 크기별 전체 geometry cache는 필요 없고, 동일 side/index coefficient만 재사용하면 충분하다.

4 sides × 18 seeds = 최대 72개 coefficient objects를 처음 사용 시 저장. band-dependent depth와 along은 기존과 동일한 연산 순서로 매번 계산; 외부에 반환되는 geometry는 새 object/array로 생성해 반환값 변형이 내부 cache에 영향을 주지 않는다. density/quality/resize와 기존 픽셀 위치·재질 유지. invalid/empty 입력은 seed를 만들지 않는다. 새 외부 코드·의존성·라이선스 없음.

## 검증

Node v22.16.0/V8 12.4.254.21-node.26, 실제 repository qml_js_loader와 source/test 원본의 Git blob 동일 확인. `node --test tests/test_edge_detail.js`: 기준 7/8 (추가 regression에서 Math.imul 2916 calls != 144), 후보 8/8, 0 failures. cold full 72 seeds × 2 calls; 반복 resize/band/quality에서 추가 hash work 0; 반환 geometry mutation isolation 검증. candidate source `7aeb0feffe6a313c3a1392366e38cfd5508ba74d`, tests `8d2b3fd93eb9e5d34fac8d1eb47c7acfe928a8f9`.

12,000 deterministic plans (length 0..3000, radius 0..100, band 4..10, all 4 sides and both quality modes); JSON exact parity. Separate vm contexts; 31 paired samples, 3 warmups, alternating order, 12,000 calls per batch, perf_hooks.performance.now(), sum of all fields checked. p50/p95 ms: 70.163/91.335 → 51.912/63.340. Median -26.0%; ~1.35×. Initial V8 Function harness (36,000 calls/batch) 365/416→196/239ms, but actual Node vm results are the primary evidence. No Qt/frame/GPU speed claim.

Raw Node samples (ms):
- baseline: 65.882,65.31,63.87,68.161,64.474,65.492,63.79,78.708,69.413,70.163,65.779,73.109,72.53,104.809,71.204,74.738,72.084,68.964,69.71,69.648,68.431,72.415,76.373,81.287,78.75,73.7,69.946,84.884,80.352,91.335,65.689
- candidate: 61.047,81.275,48.729,48.526,48.957,53.727,49.466,50.141,54.647,51.559,51.067,48.63,50.319,63.34,57.971,51.912,48.483,54.529,58.06,50.422,51.755,53.728,60.805,53.957,50.46,51.256,55.365,48.511,60.341,61.608,60.976

Actual Qt material paint/whole repository tests not run locally; CI needed. Draft.
