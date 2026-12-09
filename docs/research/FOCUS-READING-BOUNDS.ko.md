# Shared reading bounds for keyboard focus

기준 `ea85ec5a15775cec6fbdb750ffbe4d824bf0d967`. FocusScrollView는 편집 시 짧은 입력 필드도 caret만 표시해 테두리와 문맥을 잘라낼 수 있고 ToolPage는 가로 viewport를 검사하지 않아 좌우로 완전히 벗어난 컨트롤에도 세로 스크롤이 이동할 수 있다. 두 컨테이너에 공통 readingBounds를 적용하여 가로 clipping, 전체 필드 우선, 큰 편집기만 caret, 실제 padding clamp를 일치시킨다. 키보드/IME/input owner/gesture lock 변경 없음. #1625의 lease 변경과 별도 책임이며 동일 파일 병합 시 확인 필요.

V8 원격 JS 본문 RED 1 → GREEN 8/8, 56413 assertions. Qt 실제 짧은 TextArea 재편집 및 ToolPage 가로 이탈/복귀 회귀 추가. Qt/전체 CI 미실행.