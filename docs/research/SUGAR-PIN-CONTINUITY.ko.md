# Sugar Pin Continuity
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 빠른 앱의 6→4칸 재배치, 고정 목록 변경, 화면 가림으로 사용자 의도가 바뀌지 않도록 한다.

- 새 페이지와 행을 하나의 snapshot으로 발행, 생존 focus/첫 표시 앱으로 adaptive page를 결정. 명시적 pager/화살표는 지정 페이지 우선. 다른 영역의 focus는 빼앗지 않는다.
- 기존 ListSync key/객체 identity 유지. 삭제·교체·숨김·최소화·가림 중 stale launch를 막고 눌렀던 앱과 현재 앱을 대조한다. 새 타이머/그래픽 레이어 없음.
- Set으로 중복 핀 확인을 선형화. 실제 핀 순서 및 exact ID resolution은 보존.

검증: 원본은 8개 핀 중 index 4에서 compact로 바뀌면 기존 page 0에 index 4가 존재하지 않는다. 수정 후 page 1. 실제 JS 테스트 본문 10개, 1099185 assertions V8 호환 실행. Qt 회귀는 adaptive reflow/키보드 focus/가려진 입력 경계. Qt/Wayland·실기기 미실행.
