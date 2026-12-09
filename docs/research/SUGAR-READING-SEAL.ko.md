# Sugar Reading Seal — 읽기 시간이 살아 있는 알림

기준 main `8c1df618aee53ad01af8330087ff28e29db6db86`. 기존 popup expiry와 history read seal을 보존하되, 시간 정책의 상태를 실제 입력/읽기 가능 여부에 따라 하나로 통합한다. 알림이 잠시 멈춘 상태와 자동 만료가 없는 상태를 구분한다. 숨긴/비활성 카드·이전 조건의 timeout trigger가 실행되지 않도록 timer와 trigger가 같은 gate를 사용한다. 기존 D-Bus timeout 단위와 기본 duration, hover/touch/focus 이후 fresh window, replacement의 자동 퇴장 회복은 그대로다.

## 표시 및 조작
- 기존 icon seal의 16×16 자리에 읽기 중단은 두 세로 막대, 자동 만료 없음은 열린 고리 모양을 그린다. 타이머가 진행되는 동안 장식 없음. 기존 history read seal과 동시에 나타나지 않으며 새 타이머나 레이아웃 크기 변경이 없다.
- 스크린 리더의 기존 닫기 안내 뒤에 실제 읽기 상태를 문장으로 전달한다.
- keyboard Delete도 닫기 버튼과 동일한 requestClose/퇴장 애니메이션 사용. Return/Enter/Space의 modifier 및 auto-repeat 차단, 숨긴/비활성 surface의 action guard. 팝업 닫기와 history 보관 계약 유지.
- 장식만으로 상태나 조작을 전달하지 않는 Marshmallow HIG와 WCAG 2.2의 색상 단독 사용 금지 및 비텍스트 대비를 참고.

## 검증
기준판에 공통 reading gate가 없는 RED 확인. 기존/신규 생산 JS 테스트 본문 4종 842 assertions V8 호환 실행. QML 회귀 3개 영역: 실제 timer/표시 동기화·숨김·manual·history, 키보드 modifier/숨긴 activation, 동일 닫기 경로. 실제 Qt/전체 CI는 별도 확인 필요.

## 자동 증거
실제 ToastCard의 정상/held/manual/keyboard-held 화면과 읽기·닫기 영상, 실제 pointer close의 frameSwapped 및 입력 dispatch readback, modifier Delete 비교를 같은 Qt 환경에서 base/head 각각 수집한다. 기존 fixture와 동일한 모의 notification이며 현재 workflow 실행 전이다. 실제 물리 입력 또는 GPU 측정과 구분한다.

## CI 실제 실패 및 복구 (2026-12-09)
paired CI 48180294412 성공, PNG/MP4 및 JSON artifact 16233598851 실제 수집. P95 frameSwapped light 20.6656→20.7581ms / dark 20.7065→20.7303ms, close dispatch readback light 1.6241→1.8184ms / dark 2.6217→1.7197ms (12회씩). Ctrl+Delete baseline 1건 → candidate 0건, 일반 Delete 양쪽 1건. 단, 캡처를 실제 열어 보니 제목·본문이 빠지고 로그에서 theme/center undefined 다수 확인. QML required property와 같은 fixture ID의 자기 참조가 원인으로 판단되어 이름을 분리하고 다시 수집한다. 기존 픽셀 자료는 시각 승인으로 사용하지 않는다.
