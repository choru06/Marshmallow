# AdjustRow — 키 release가 포인터 트랜잭션을 종료하지 않도록 입력 소유권 분리

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 실제 [Qt 실패](https://github.com/choru06/Marshmallow/actions/runs/48297535075/job/148280802880): 누른 채 오른쪽/Shift+왼쪽 입력 후 preview 1.75→1.6. [QQuickSlider 소스](https://codebrowser.dev/qt6/qtdeclarative/src/quicktemplates/qquickslider.cpp.html)에서 네이티브 keyReleaseEvent가 모든 키에 pressed=false를 적용하고 Left/Right가 modifier와 무관하게 값을 변경하는 사실을 확인했다.

AdjustRow가 직접 처리하는 키는 release까지 소유한다. 포인터가 활성/종료 대기/취소된 상태에서는 어떤 key release도 native pressed writer에 전달하지 않는다. 유효하지 않은 modifier의 Left/Right도 네이티브 fallback에서 차단한다. 무관한 키 press와 idle release는 보존하며 실제 Shortcut routing은 앞서 처리된다. 기존 저장/취소/범위/geometry/feedback 유지, 추가 노드/타이머 없음.

생산 QML 함수 추출 및 native fallback 모델 V8 0/2→2/2, 69 assertions. 실제 Qt 기존 회귀에 12개 키/수정키 조합 및 idle 경계를 추가. Qt/CI 재실행 필요.