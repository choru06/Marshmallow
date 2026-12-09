# 전환기 카드의 누름 소유권과 좁은 화면 제목

기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 #1414 탐색 버튼과 #1388 도크 ID 변경은 별도이며 native switcher의 ListView delegate 경로입니다. Qt [TapHandler](https://doc.qt.io/qt-6/qml-qtquick-taphandler.html)와 [ListView](https://doc.qt.io/qt-6/qml-qtquick-listview.html)의 delegate 수명, passive grab을 참고합니다. 기존 switcher가 창의 생존·세대는 검증하지만 release 때의 modelData를 선택하므로 press의 목록과 identity가 보존되지 않습니다. 누름 시 row, 목록 참조, presentationRevision을 캡처, 목록 재구성 또는 delegate 재할당/취소 시 실행하지 않습니다. 접근성 직접 press와 키보드 commit은 기존대로 현재 선택을 사용합니다. 일반 metadata 변경으로 frozen rows가 보존되면 정상 press도 보존됩니다. 짧은 화면에서 workspace/output이 이름을 가리는 문제는 제목 우선(컨텍스트 후행)으로 해결합니다. 48px 슬롯/기존 모션 유지.

V8 생산 JS의 기존/신규 테스트 본문 16개, 30872 assertion 통과. 2~64개 창 모든 누름/제거 조합 89439개에서 기존 release target만 검증하면 모두 허용되지만 후보는 모두 취소. 실제 Qt delegate 재사용을 입증한 수치가 아니라 의도 경계의 조합 검사. 실제 mouse press/release 사이 membership 변경 및 fresh tap Qt 회귀 추가, Qt/Wayland 실행 미확인. 실기기 touch/키보드/접근성, 가로·세로, 축소/확대 글꼴, RTL, reduced motion 검증 필요.

자체 리뷰 후 delegate의 JS wrapper 동일성에 의존하지 않도록 ID/appId/revision 값 캡처로 보완하고, 취소 상태는 card 자체에 보관해 초기 modelData 할당에서 미생성 child 접근을 피했습니다. Qt 회귀에서 실제 press capture가 발생했는지 먼저 확인합니다.
