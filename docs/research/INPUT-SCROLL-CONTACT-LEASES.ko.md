# 입력 경험 통합 VI — 스크롤 잠금의 접촉 소유권

2026-12-09 · Wave 5B 통합 main `16a4d8c5`에서 독립적으로 시작.

## 근본 원인
기존 FocusScrollView, ToolPage, Controls의 sheet/radio Flickable은 네 곳에 중복된 정수 카운터로 스크롤 잠금을 관리했다. 소유권이 없는 release도 다른 holder의 카운터를 줄일 수 있으며, presentation이 숨겨지거나 parent가 바뀌어도 기존 holder가 다음 presentation의 잠금에 영향 줄 수 있었다. Controls의 focus reveal은 holder의 존재를 검사하지 않아 중첩 리스트가 접촉 중 이동할 가능성도 있었다.

## 구현
- ScrollContactLogic.js: acquisition마다 재사용하지 않는 안전 정수 lease. release는 정확히 해당 lease만 제거. duplicate/orphan/stale release는 완전한 no-op. lease count와 locked 상태를 한 객체로 원자적으로 publish한다. ID exhaustion에서 wrap하지 않고 획득 실패로 닫는다.
- ScrollContactLock.qml: 네 스크롤 뷰에 공통 적용. 기존 160ms resting hold와 slider 즉시 hold를 유지. 빠른 drag에서는 timer를 중단한다. 마지막 lease의 해제만 잠금을 해제한다. 숨김/비활성/창 최소화/창 focus loss에서 pending timer와 lease를 폐기한다. FocusScrollView의 content item 교체도 무효화한다.
- PointerPull은 모든 실제 스크롤 조상과 해당 lease를 쌍으로 보유하고 원래 owner에 정확히 반환한다. 재진입, 직접 reparent, host focus loss, grab cancel 이후 같은 contact를 재활성화하지 않는다. following control은 실제 PointHandler의 활성 접촉이 있어야 잠금을 얻으며 키보드 press만으로는 잠그지 않는다. slider mode는 기존 pressed 기반 계약을 보존한다. queued cancel callback을 소유 Timer로 교체한다.
- Controls와 nested radio list의 keyboard focus reveal은 접촉이 모두 해제된 후 현재 focus를 다시 검사한다. drag, hidden/disabled, focus loss에서 오래된 reveal을 폐기한다. viewport content clamp는 기존대로 유지한다.
- 새 파일을 start.sh runtime/doctor 검사 목록에 등록. 별도 PR #1570의 SemanticKeys.js도 해당 브랜치에서 필수 목록에 추가했다.

## 검증
- 실제 Node v22.16.0 `node --test tests/test_scroll_contact_leases.js`: 3 passed. 원격 Git blob hash와 동일한 소스 `35d3ec48c5233e633d5627844e59abb6237c47e7`, 테스트 `d76756c84d94a13a4930da14f8b6c929627b29c3` 검증 후 실행.
- 128×512 = 65,536개의 seeded acquire/begin/release/stale/reset 전이를 독립 Set oracle로 대조.
- 커밋된 세 JS 테스트의 10개 callback을 V8 + 최소 Node VM/API 대역에서 실행: 10 passed. QML 함수 추출 및 JS 단위 검증이며 실제 Qt runtime 결과와 구분한다.
- 기존 QML 실입력 회귀를 lease API로 이관. 새 presentation reset, duplicate release, nested holder release, 직접 reparent 중 contact 회귀 추가. Qt Quick runtime 부재로 미실행.
- 로컬 GitHub DNS 제한으로 API의 고정 커밋으로 작업. 전체 CI/실기기 테스트 전 draft.

## 범위 및 병합 게이트
정확한 owner lifetime은 직접 reparent, visibility, enabled, window state, Qt grab loss를 기준으로 처리한다. 임의의 조상 subtree 재배치가 grab 취소를 전혀 발생시키지 않는 경우, Qt 런타임에서 추가 확인이 필요하다. 실제 mouse/touch/stylus, keyboard-only focus, nested list, animation off/reduced motion, rapid hide/show, rotation, pointer cancel을 확인한다. 스크롤 잠금은 입력 지연의 실측이나 터치패드 protocol의 검증을 대체하지 않는다.

[Qt PointerHandler](https://doc.qt.io/qt-6/qml-qtquick-pointerhandler.html), [Qt Timer](https://doc.qt.io/qt-6/qml-qtqml-timer.html), [Qt Flickable](https://doc.qt.io/qt-6/qml-qtquick-flickable.html) 계약과 기존 HCI 정책을 따른다.

## 스크롤 잠금의 Qt 바인딩 재진입 회귀

실제 Qt 6.12 CI에서 `count`, `locked` 계산 바인딩이 동기 관찰자의 재획득 중 재평가되어 binding loop가 발생했다. 내부의 단일 lease 상태를 먼저 기록하고 표시용 속성은 명시적으로 발행한다. 각 발행 후 현재 상태가 같은지 검사하여 이전 호출이 새 소유자의 표시 상태를 덮지 않는다. 기존 지연 잠금, 토큰 단조 증가, 에피소드별 lockStarted 1회 및 오래된 토큰 해제 정책은 유지한다. 포인터의 holding 발행 수정은 별도 PR #1852에서 다룬다. JS 하네스는 실제 함수의 명시적 속성 발행을 모사하고 Qt 테스트는 실제 재진입 경고 없이 새 접촉이 살아남는지 검증한다.
