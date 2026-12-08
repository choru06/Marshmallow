# Focus Continuity
공통 FocusScrollView와 ToolPage의 서로 다른 포커스 reveal 수식을 공유 기하로 통합. 변환 및 중첩 clip을 고려하며 큰 편집기는 새 포커스에서만 상단 정렬, layout 변경에는 이미 보이는 부분을 보존. 수동 스크롤 중 포커스 복원 금지와 기존 입력 lock 유지, 콘텐츠 축소 후 clamp. 소유 Timer로 지연 콜백 수명 관리. JS 실제 소스 테스트 40002개 단언 통과. 기존 QML 회귀 추가; Qt/Wayland 런타임 미검증.

자체 리뷰: 다른 창의 포커스는 좌표 변환 호출 전에 조상 확인으로 제외하고 해당 regression을 추가했다. QML 초기화 중 Timer 참조도 방어했다.