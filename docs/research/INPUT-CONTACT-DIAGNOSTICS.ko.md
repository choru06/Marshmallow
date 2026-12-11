# 입력 경험 통합 V — Sugar Contact Check: 전달 이벤트별 독립 진단

2026-12-09 · Wave 5B 통합 main `16a4d8c5`에서 시작. #1512/#1533/#1570의 compositor/launcher 변경은 중복 구현하지 않는다. 이 변경은 기존 제어 센터의 InputCheckCard를 확장한다.

## 발견 및 구현

1. 기존 진단은 MouseArea의 마우스 이벤트를 모두 클릭으로 기록하고, 직접 다중 터치의 접촉/이동/해제/동시 접촉을 검사할 수 없었다. Mouse/TouchPad 전용 TapHandler와 WheelHandler, mouseEnabled:false인 별도 MultiPointTouchArea, Stylus/Airbrush 전용 PointHandler/HoverHandler로 Qt가 전달한 이벤트 종류를 분리한다. 이는 **물리 장치의 신원을 인증하는 방법이 아니다**. 드라이버가 이미 마우스로 변환한 입력과 합성 테스트 이벤트는 Qt가 전달한 유형으로 보인다.
2. 터치 최대 10개를 표시한다. 새 down만 live slot을 열고 중복 down, orphan move/up, 비유한 좌표를 거부한다. 8 logical px 이상의 이동, 정상 up, 동시 2개 이상을 별도 확인한다. cancel은 up으로 기록하지 않는다. 영역 크기 변경/비활성화/포커스 상실/초기화에서 live contacts를 폐기한다. 전용 패드 내에서 drag threshold에 도달한 터치를 grab하되 패드 밖의 기존 페이지 스크롤은 유지한다. 최대 10개 제한은 하드웨어 접촉 최대치의 인증이 아니다.
3. 펜 hover/contact/유효한 pressure 값 수신을 고정된 세 항목으로 관찰하고 현재 입력만 표시한다. 0이나 1 등의 유효한 값 하나만으로 필압 센서/정밀도를 확인했다고 표시하지 않는다. 세션 generation에 묶어 reset 이전 접촉이나 hover를 재사용하지 않는다. 기울기, 팜 리젝션, 지연 측정은 이 UI에서 판정하지 않는다.
4. Enter/키패드 Enter, 좌우 Shift 등 여러 물리 키가 한 표시 타깃을 공유하면 기존 held 집합은 첫 release에서 타깃을 지웠다. nativeScanCode가 있는 경우 accepted held key의 volatile identity로 사용하고 없는 경우 Qt semantic key+keypad bit를 사용한다. 마지막 source가 해제될 때만 표시를 해제한다. release 당시 modifier/semantic key가 바뀌어도 press의 source로 처리한다. 키 그룹/포커스/세션을 벗어나면 volatile source를 버린다. Qt에서 구별할 수 없는 같은 scan code를 보내는 두 키보드나 native code가 없는 변환 입력은 독립 식별을 보장하지 않는다.
5. doubleTapped는 같은 generation에서 관찰한 두 탭만 확인한다. 포커스 상실 시 generation을 갱신해 이전 눌림과 release를 분리한다. 보고서는 고정 항목별 확인 개수와 최대 동시 접촉 개수만 복사한다. 좌표, scan code, device ID, 누른 키 순서, pressure 값은 내보내지 않고 파일·로그·네트워크에 저장하지 않는다. live 접촉 이동/held-state 변화가 아닌 보고서 자체가 바뀌는 경우에만 복사 완료 표시를 초기화한다.

## 근거

[Qt MultiPointTouchArea](https://doc.qt.io/qt-6/qml-qtquick-multipointtoucharea.html), [TouchPoint](https://doc.qt.io/qt-6/qml-qtquick-touchpoint.html), [TapHandler](https://doc.qt.io/qt-6/qml-qtquick-taphandler.html), [WheelHandler](https://doc.qt.io/qt-6/qml-qtquick-wheelhandler.html), [KeyEvent](https://doc.qt.io/qt-6/qml-qtquick-keyevent.html), [QKeyEvent](https://doc.qt.io/qt-6/qkeyevent.html). Qt는 press/release/cancel을 별도로 전달하며 pointer handler의 device 필터를 제공한다. nativeScanCode는 제공되지 않을 때 0이다.

## 검증

- 실제 Node v22.16.0: `node --test tests/test_input_contact_diagnostics.js` 신규 6개 통과, 실패 0. Git blob hash로 원격 커밋과 바이트 동일 확인: production JS `ca41d4938a6d54914a06a89550ecbc5154500ad3`, test `944d3e91304836d0c7b89fb5e4025cc8943714aa`.
- 커밋된 JS와 신규/기존 3개 테스트 파일 18개 콜백을 별도 V8 환경에서 최소 Node API 대역으로 실행, 실패 0. 실제 Node 전체 suite 실행과 구분한다.
- 합성 무작위 128×512=65,536 접촉 전이에서 독립 Set 기반 oracle과 contact ID 집합, peak, 정상 해제/동시 접촉/접촉 플래그 대조. 1,001개 유효 pressure 값, invalid/duplicate/orphan/reset, 동시 Enter key alias와 늦은 release 회귀 포함.
- Qt Quick 실제 이벤트 경로용 suite 4개 추가: touch/mouse 분리, 동시 2접촉 이동/해제, reset 중 접촉 격리, copy receipt 안정성. Qt Quick runtime 부재로 미실행. QTest의 합성 touch가 실제 digitizer를 입증하지 않는다.
- 로컬 clone DNS 제한으로 GitHub API의 고정 commit 기준 작업. CI와 Qt runtime 및 물리 장치 확인 전 draft 유지.

## 병합 전 실기기 게이트

직접 터치스크린의 1~10개 접촉, 터치 취소/화면 회전/페이지 스크롤, 물리 마우스/터치패드/펜의 Qt 전달 유형, 펜 hover/tip/pressure, 더블클릭 및 reset 경계, 좌우 수정키/키패드 Enter, 잠금·창 비활성화에서 volatile 상태 정리를 검증한다. 입력 이벤트 수신 확인과 하드웨어 정상 판정은 구별한다. 게임패드 raw input 진단, 펜 기울기, 팜 리젝션, latency 측정 및 compositor의 별도 입력 PR 병합은 남아 있다.

## 실제 Qt의 동기 키 상태 게시

Qt 6.12 CI에서 `heldKeySources` 계산 바인딩이 평가되는 동안 관찰자가 세션을 초기화하면 동일 바인딩의 재진입 경고가 발생하고 초기화된 표시가 덮어써졌다. 단일 keyState가 실제 소유권을 가지며 공개 observation과 sources는 읽기 전용 직접 alias로 게시한다. 각 신호 뒤 상태 identity를 다시 확인하여 이전 발행이 새 세션의 값을 덮지 않는다. 반복 이벤트는 같은 값을 재게시하지 않는다. 실제 생산 함수의 동기 notification 테스트와 두 공개 신호에서 세션을 초기화하는 Qt 회귀를 검증한다. 복사 요약에 scan code나 키 이벤트 이력을 포함하지 않는 기존 계약을 유지한다.
