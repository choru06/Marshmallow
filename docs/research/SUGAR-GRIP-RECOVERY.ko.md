# Sugar Grip Recovery — 놓는 순간에도 유지되는 폼

기준: `da4bce187ead90236a5bd12cf4e152bbd63aafb8`. 기존 Sugar Grip은 활성 제스처만 안내문 band를 확보한다. 따라서 좁은 높이 또는 큰 글꼴로 압축된 캡슐은 cancel/release의 active=false 순간에 band 전체가 사라지면서 폭·높이·위치가 이전 paint에서 순간 점프한다. 공간 pose의 settle이 시작돼도 이미 한 프레임의 불연속이 생긴다.

## 표현 및 수정
- [Apple HIG Motion](https://developer.apple.com/design/human-interface-guidelines/motion), [Qt NumberAnimation](https://doc.qt.io/qt-6/qml-qtquick-numberanimation.html), HIG Chapter 2의 중단 연속성을 적용.
- 실제 release/cancel 시 안내 문구·detent는 즉시 해제, 확보했던 paint band는 기존 hintReveal 값으로 연속 복원. 공간/의미를 분리하고 해제 가능 상태를 늦게 보여주지 않는다.
- 활성 안내 영역과 텍스트의 조작 계약, 고정 입력 면, 기존 SwipeGesture 임계값은 변경하지 않는다. presentation이 없거나 reduced motion이면 기존 즉시 정착. 추가 타이머/애니메이션/렌더링 노드 0.
- 매우 제한된 크기는 기존의 면적 축소를 유지하되 시간축에서만 연속화한다. hintReveal overshoot는 기존 gripY와 동일하게 clamp한다.

## 검증
- 실제 원격 JS의 기존/신규 테스트 본문을 V8에서 실행: 신규 RED 2, 전체 GREEN 7 tests / 64442 assertions. Node test runner 및 전체 CI는 미실행.
- 기존 tst_surface에 실제 터치·cancel 직후 좌표/크기 불변, 양방향 정착 회귀 추가. Qt 실행 및 전후 이미지·프레임 시간 미검증. Draft 유지.

## 실제 전후 증거 수집
기존 Sugar Detents workflow가 이 PR에서 자동 실행된다. `tests/render_sugar_detents.py`에 실제 large text hint가 paint band를 약 1px로 제한하는 시나리오를 추가했다. 양방향 cancel 직전/직후 geometry delta JSON, PNG 및 별도 MP4를 생성한다. 기존 별도 timing pass의 QTest dispatch와 frameSwapped 간격도 수집하지만 constrained capture의 grab 비용을 frame timing으로 사용하지 않는다. 실행 및 artifact 검토는 아직 필요하다.
