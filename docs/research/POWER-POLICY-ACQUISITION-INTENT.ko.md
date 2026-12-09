# 전원 정책: 전환과 공유 mutation lease의 원자성

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. PowerPolicyState.observe는 전원 전환을 먼저 소비하고 beginMutation을 호출합니다. QML property 변경은 동기 신호를 발생시킬 수 있어 이 호출 중 AC 재연결, 정책 비활성화, 수동 프로필/지원 목록 변경이 가능합니다. 기존 epoch 및 eligible 재검사는 동일 epoch에서의 반전/수동 설정 변경을 놓칩니다. 이미 같은 프로필로 변경되었거나 지원 목록에서 사라진 target도 전송할 수 있었습니다.

구체적인 전환 intent(모니터·device·epoch·plugged·기존 profile·target)를 acquisition 동안 보존하고 동기 입력 변경에서 영구 폐기. 공유 lease 자체의 busy 변경은 무효화 이유가 아니지만 별도 monitor action busy는 최종 확인합니다. 취소 시 정확히 획득한 lease만 null로 해제, 자동 replay 없음. 기존 완료 token·owner 계약 유지. [Qt property binding](https://doc.qt.io/qt-6/qtqml-syntax-propertybinding.html) 및 기존 #1553의 명령 소유권과 별도 전원 정책 경계.

V8에서 실제 QML 함수 추출 및 기존/신규 테스트 콜백 4개, 50 assertions 통과. 실제 Qt Quick regression 추가(미실행), 실제 Node runner 및 전원 프로필 서비스는 아직 미실행.

추가 자체 검토: 실제 non-notifying object gate를 baseline publication 이전부터 sendRadio 직전까지 유지하며, lease/message 신호에서도 재검사. baseline/message reentry 회귀 추가. V8 콜백 5개, 61 assertions 통과.
