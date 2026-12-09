# Shared reading bounds for keyboard focus

기준 `ea85ec5a15775cec6fbdb750ffbe4d824bf0d967`. FocusScrollView는 편집 시 짧은 입력 필드도 caret만 표시해 테두리와 문맥을 잘라낼 수 있고 ToolPage는 가로 viewport를 검사하지 않아 좌우로 완전히 벗어난 컨트롤에도 세로 스크롤이 이동할 수 있다. 두 컨테이너에 공통 readingBounds를 적용하여 가로 clipping, 전체 필드 우선, 큰 편집기만 caret, 실제 padding clamp를 일치시킨다. 키보드/IME/input owner/gesture lock 변경 없음. #1625의 lease 변경과 별도 책임이며 동일 파일 병합 시 확인 필요.

V8 원격 JS 본문 RED 1 → GREEN 8/8, 56413 assertions. Qt 실제 짧은 TextArea 재편집 및 ToolPage 가로 이탈/복귀 회귀 추가. Qt/전체 CI 미실행.

최신 main `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`의 ScrollContactLock lease 및 polygon/axis-aligned 최적화를 보존한 merge commit으로 충돌 해결. 최신 baseline/후보의 전체 focus JS 테스트 본문과 실제 fixture workload를 V8 실행: 8/9 → 9/9, 122221 assertions. 이전 main 대상 실제 Node 8/8은 유지 기록이며 최신 main 병합 후 Node 재검증은 별도 필요.