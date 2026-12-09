# Sugar Ripple — 정확한 둥근 접촉 파동

기준 main 4b3b9bbfd13fa006c166804aba5b97acb65d2b2f. 기존 rippleGeometry는 반경에 따라 직사각형 전체의 inset을 키워 실제 경계보다 훨씬 작은 링을 만들고 충분한 여유가 있는 접촉도 이동시킨다. 48×48 원형 버튼의 정중앙에서 r=24일 때 기존 최대 반경은 약 14.97px; 실제 경계에서 2px를 확보하면 22px다.

- 둥근 사각형의 정확한 erosion에 실제 접촉을 Euclidean projection한다. 최소 가시 링 여유를 만족할 때 이동하지 않고, 그 외에는 필요한 최단 거리만 이동한다.
- 원래 경계의 signed distance를 이용한 최대 반경. 2px 안쪽 여유 유지; 기하학적 증명과 독립 직선/quarter arc 거리 oracle 및 ring sample 검증.
- QML에서 geometry/contact envelope와 phase를 분리하여 기존 한 clock의 매 frame에는 보간만 실행한다. 별도 타이머, texture, shader, input plane 없음. 접근성 및 opacity/phase 정책 유지.
- 실제 motion.js 함수 테스트 RED 1/4 → GREEN 4/4, 576544 assertions (V8). 기존 실제 Qt suite에 envelope 재사용 및 원형 경계 검증 추가.
- 기존 Sugar Skin paired fixture에 opt-in ripple study 및 실제 phase/radius capture metadata 추가. 해당 회귀가 변경될 때에만 동일 라이트/다크 baseline/candidate를 ripple mode로 비교. 기존 다른 사용자는 기본 fixture를 유지.
- 로컬 Qt 런타임 부재, 실제 픽셀 및 GPU/입력 측정 미확인. CI 결과 전 draft.
