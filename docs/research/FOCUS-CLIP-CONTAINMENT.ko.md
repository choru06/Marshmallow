# Focus clipping: exact containment fast path

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. FocusScrollView 및 ToolPage가 공유하는 mapped focus clipping에서 사각형 안에 완전히 포함된 quad는 Sutherland–Hodgman 네 단계의 배열 생성/교차 연산이 필요 없다. 실제 네 corner가 정확한 축 정렬/90도/반사 사각형인지 확인하고 모든 점이 내부일 때 원래 polygon을 반환한다. 회전·shear·부분 교차에는 기존 알고리즘. 수평 viewport 안에 완전히 포함된 경우도 clipX 2회 생략. 마지막 Y extent의 임시 배열 제거. geometry/threshold/scroll 정책/시각적 결과 유지.

검증: 실제 production JS V8 실행, 기존 focus geometry 6개 테스트 + original clipping differential (25,000 mixed + 1,000 contained) 전부 통과, 82384 assertions. 앞선 25,000 random mixed에서 6,641개 유효 결과 포함, byte-identical JSON. 50,000 calls/sample, 3 warmups + 15 alternating pairs, V8 Date.now model: contained P50 746→352ms/P95 832→403ms; mixed P50 342→349ms/P95 384→380ms. 일반 축 정렬 경로 개선, mixed 중앙값 약 2% 비용 증가를 공개하며 Qt event/render latency 주장 없음. 실제 benchmark 스크립트는 performance.now 사용. 기존 Node 테스트 파일은 CI glob에 포함됨. Qt runtime 미실행, Draft.

```sh
node --test tests/test_focus_geometry.js
node tests/benchmark_focus_geometry.js
```
