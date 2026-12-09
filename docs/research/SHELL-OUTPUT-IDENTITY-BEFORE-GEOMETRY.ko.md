# 화면 식별과 기하 관측의 분리

기준 main 16a4d8c568bd56edc8df0052e80f53591b2b710f. Wayland [wl_output.name](https://wayland.freedesktop.org/docs/html/apa.html) 및 [xdg-output](https://wayland.app/protocols/xdg-output-unstable-v1): 이름은 현재 compositor instance의 live globals에서 유일하나 재연결 시 재사용될 수 있다. #1527은 outputctl의 활성/비활성 백엔드 목록이며 본 변경은 실제 QML screen 객체를 사용하는 창 귀속·독·활성 화면 계산에 해당한다.

기존 windowOutputTopology는 0 크기/비정상 좌표 객체를 먼저 제거하므로 동일 이름의 다른 live 객체를 정상 화면으로 잘못 확정한다. 이름 검증을 기하 검증보다 먼저 수행하며, 명확하지 않은 이름은 전체 topology를 거절한다. 다른 이름의 일시적 기하 누락은 기존 정책대로 제외. 명시적 compositor output은 기존 windowsWithOutputs 계약 그대로 유지. activeScreen도 동일 validator를 사용해 first-match 우회를 제거한다. 설치·의존성·IPC·시각 토큰 변경 없음.

검증: 고정 main과 후보 전체 StandaloneLogic.js를 동일 V8 격리 환경에서 실행, 새 회귀 72 assertions 중 main 60 불일치 → 후보 72 모두 통과. 추가로 정상 16-output 10,000개 geometry 입력 전후 귀속 결과 동일. QML activeScreen 연결은 정적 검토. 실제 Node suite, Qt, Wayland hotplug, 물리 출력 미실행. 기존 tests/test_standalone_logic.js 및 CI 사용. 실제 GPU/프레임 개선은 주장하지 않는다.
