# Sugar Rest — 네이티브 페이지의 표시 수명

기준 main `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. MallowPageMotion은 shell MotionTransition의 동일한 pose, velocity, easing을 사용하지만 기존 wrapper가 presentationActive를 연결하지 않았다. 숨긴 창에서 논리적 탭 선택이 바뀌거나 복귀 전 리스트 재생이 요청되면 이전 writer가 계속 실행될 수 있었다. AdaptivePane은 animate를 강제로 끄는 방식으로 별도 처리했다.

- 논리적 목적(active)과 실제 표시 가능 여부(presentationActive)를 분리하고 기존 공유 MotionTransition의 retire/settle 기능에 전달한다.
- Gallery의 탭, 모든 AdaptivePane 슬롯 및 Notes의 내부 목록(바깥 슬롯이 선택된 상태만)을 연결한다. 숨김/최소화 중 최신 논리 상태는 반영되나 새 paint clock은 시작하지 않는다. 복귀 시 과거 phase가 다시 시작되지 않는다.
- 재생 요청은 실제 표시 중인 선택된 resting page에서만 수용한다. 사용자 입력, 기존 compact/wide geometry, velocity continuity, focus 및 draft 보존은 유지한다.
- 별도 시간축, Canvas, shader, layout writer 없음. 실제 modal Popup의 Qt 진입/종료 수명은 이 PR 범위에서 변경하지 않는다.

검증: 생산 wrapper의 실제 replay 함수와 배선 V8 RED 2 → GREEN 2 tests/16 assertions. Gallery 실제 Qt hide/restore/visible transition regression 추가. 기존 test_transition_presentation.js와 native Qt suite가 CI에 포함된다. 현재 컨테이너에는 Qt6/PySide6 및 GitHub DNS가 없어 실제 창/프레임 측정은 미실행이다.
