# 입력 경험 통합 V — 셸 한 손 조작과 제어 센터 포커스 소유권

2026-12-09 · Wave 5B main 16a4d8c5 기준. #1512, #1533, #1570의 변경을 복제하지 않는다.

## 실제 설계

- [Apple Reachability](https://support.apple.com/guide/iphone/use-reachability-iph145eba8e9/ios), [Android one-handed mode](https://support.google.com/accessibility/android/answer/12652418), [WCAG 2.2 2.5.7 Dragging Movements 및 2.5.8 Target Size](https://www.w3.org/TR/WCAG22/), [WCAG2ICT](https://www.w3.org/TR/wcag2ict-22/)의 도달성 및 단일 포인터 대안을 참고한다. WCAG 준수를 실측 인증했다는 뜻은 아니다.
- Config의 reachHand는 off/left/right 이외 입력을 off로 정규화. 기존 파일 기본값 off, profile export/look-only/reset에서 제외. 설정 쓰기에는 기존 원자적 Config 경로를 재사용. 앱 보관함의 검색 결과는 allowlisted setting focus로 이동만 하며 실행하지 않는다.
- 화면 전체 magnification 또는 wl_surface transform을 변경하지 않는다. 일반 앱과 전체 앱 보관함의 기존 geometry/입력 유지. 비전체 셸 패널의 하단 및 좌우 placement는 동일한 panelBounds 기반 hit/blur 영역에 반영된다. reach 모드에서 chip/shared morph와 panel scale은 비활성화하여 목표 좌표와 터치 타깃을 보존한다. 취소 및 설정 변경 시 기존 gesture transaction을 폐기한다. 상단 chip swipe는 release-only open으로 전환한다.
- portrait 높이 >=720에서 controls/appearance만 높이 64%로 제한하되 560px 또는 실제 layout minimum 중 큰 값 이상을 보장한다. 화면 높이보다 큰 강제 viewport는 만들지 않는다. 복잡한 창 선택/도구/캡처에는 강제 높이 제한을 적용하지 않는다. 48px 하단 닫기/뒤로, 기존 키보드/접근성 버튼 계약을 사용. busy close guard 유지. 넓이 >=480인 앱 바에 직접 제어 센터 버튼을 추가하며 기존 dock focus 순서와 auto-hide 보호에 편입한다.
- Controls의 focus reveal은 이전에 원시 item.y/height만 사용하고 hold 중에도 scroll했다. 공통 FocusGeometry의 실제 transform/clip/horizontal reachability와 origin-aware range를 사용한다. focus ancestry 변화는 coalesced timer, 접촉 중에는 마지막 release까지 deferred, manual movement는 pending reveal과 retry 폐기. 같은 focused control의 명시적 편집/활성화는 다시 follow한다. 이는 #1512의 캐럿 변경과 별개인 Controls 전용 경로다.

## 검증

- 실제 Node v22.16.0 테스트 2개, hand geometry 1,620 및 height 10,080 조합 통과. production ReachLayout.js, test_reach_layout.js, 기존 qml_js_loader.js의 Git blob SHA를 원격과 대조하여 동일한 바이트임을 확인.
- 실제 커밋된 SettingsSchema.js(두 local import 포함), LauncherLogic.js를 V8의 최소 QML namespace loader로 실행. 기본값/유효·무효 값/테마 프로필 제외/검색 alias 및 focus target 33개 assertion 통과. 전체 Node schema suite 실행과는 구분한다.
- QML surface(placement, full mode 보존, 48px, gesture cancellation, 키보드 close/back), dock(480px 이상 진입, 360/480/800 레이아웃), setting focus(무쓰기), controls(복수 contact lock, focus reveal, manual scroll) 회귀 추가. Qt runtime 부재로 실행하지 못했다. 전체 CI, 실제 화면·포인터 장치 검증은 병합 전 필수.
- 로컬 clone DNS 실패. GitHub API에서 고정 main 기반으로 커밋 작성. 기존 PR을 병합하거나 수정하지 않는다.

## 제한 및 다음 게이트

좁은 480px 미만 앱 바에는 추가 버튼 없음. 화면 전체 one-handed scaling, 앱 배치, 전체 앱 보관함의 입력 영역 재배치, 키보드/IME 자체 이동, 물리 손 도달 범위 실측은 미구현. 실제 touch/pen, 세로/가로, 100/125/150% 배율, 큰 글꼴, 왼손/오른손, 동작 감소, busy 작업, focus/scroll/drag 취소, native hit region 및 Qt warning-free 실행 확인 필요. 높이/폭 비율은 설계값이지 사용자 실측의 최적값이 아니다.
