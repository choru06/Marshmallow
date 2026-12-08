# Confirmation Viewport — 길어진 확인 내용과 고정 액션

기본 메시지형 Dialog에서 긴 안내·경로·번역 문자열이 창 바깥으로 버튼을 밀어내지 않도록 header/footer와 여백을 먼저 예약하고 본문만 스크롤한다. 기존 사용자 정의 contentItem의 계약은 유지한다. 키보드 Home/End/화살표/Page 이동은 본문 포커스에서만 동작하며 Escape/취소 기본 포커스와 Qt modal 생명주기는 유지한다. 열 때 읽기 위치 초기화. JS 신규 테스트 2017개 단언 통과, 실제 Gallery 작은 창·긴 텍스트·키보드·재열기 회귀 추가. Qt 런타임 미실행.