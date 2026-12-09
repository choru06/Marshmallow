# Sugar Contact — 빠른 도구의 손끝과 스크롤 경계
기준 8c1df618aee53ad01af8330087ff28e29db6db86. 공통 PointerPull은 acquireScrollLock/releaseScrollLock 계약을 가진 조상 뷰만 잠급니다. FocusScrollView에는 해당 계약이 있으나 ToolPage에는 없습니다. 빠른 도구를 누르는 동안 포커스 reveal이나 flick으로 실제 입력 위치가 바뀔 수 있습니다.
ToolPage에 같은 즉시/160ms 지연 계약을 연결합니다. 빠른 수직 드래그는 그대로 스크롤, 의도적인 hold 이후 flick 금지, 포커스 reveal은 마지막 holder release 이후 1회. 실제 drag는 pending reveal 취소. 기존 PointerPull·MotionStyle·Flickable 재사용. 장식 animation/Canvas 추가 없음. 제스처 판정 기준을 바꾸지 않음.
기준 lock API 부재 확인(RED), 후보 실제 QML 함수 V8 3개 상태 전이 테스트 통과. 실제 Qt Quick 버튼/숨김/터치/포커스 회귀 추가. Qt 런타임 및 CI 전 Draft.
