# Sugar Receipt — 저장 완료를 읽을 수 있는 시간

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 기존 StatusChip의 rest timer는 kind=applied와 부모 presentation만 만족하면 시작된다. 따라서 진입/상태 nudge 동안에도 읽기 시간 차감이 시작되며, 느린 motion recipe나 짧은 receipt 설정에서 완료 문구가 충분히 읽히기 전에 사라질 수 있다.

기존 reveal/nudge writer의 현재 값과 running 상태를 함께 검증해 완전히 정착한 뒤 기존 timer가 시작되도록 한다. 중간 overshoot의 1 교차는 정착으로 보지 않는다. 숨김/최소화/장애 정책 및 즉시 실패 alert, 모션 off의 즉시 표시 유지. 추가 타이머/렌더 노드/애니메이션 없음. [Qt Animation.running](https://doc.qt.io/qt-6/qml-qtquick-animation.html) 상태 읽기 참고.

기존/후보 JS 테스트 본문 V8 RED 1 → GREEN 4/4, 135388 assertions. 실제 Qt fixture에서 entry/nudge/hidden/reduced 정책의 읽기 창 검사 추가(미실행). 전체 CI/실기기 검증 대기.