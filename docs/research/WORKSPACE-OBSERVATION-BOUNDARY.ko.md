# 작업 공간 복원과 출력 이동의 관측 경계

기준 main `8c1df618aee53ad01af8330087ff28e29db6db86`. 독립 셸/daemon의 실제 코드에서 두 가지 문제를 재현했다. (1) 대기 중인 창이 목표 작업 공간에 도착한 뒤 사용자가 원래 공간으로 되돌리면, 기존 큐는 원래 이동을 다시 실행할 수 있다. (2) 화면 이동 메뉴의 workspace ID는 출력 변경 후에도 같은 ID일 수 있는데 daemon은 기존에 출발/도착 ID만 확인했다. Niri/Hyprland의 작업 공간은 출력에 이동할 수 있다. [Niri IPC](https://niri-wm.github.io/niri/IPC.html), [Hyprland dispatchers](https://wiki.hypr.land/0.54.0/configuring/dispatchers/)의 별도 요청 경계를 고려한다.

도착 관측을 불변의 transaction 상태로 유지한다. ACK 이전의 도착도 기록하고, 다시 움직인 창은 사용자 소유로 간주하여 전체 복원을 중단한다. 화면 이동/배치 복원은 출발 및 목적 출력까지 daemon 요청에 담는다. 화면 이동만 대상 작업 공간의 active 상태를 요구한다. 일반 workspace 이동 및 ext-toplevel의 출력 없는 계약은 기존 경로를 유지한다. daemon이 실제 IPC를 보내기 직전에 최신 snapshot으로 검증하나, 별도 compositor IPC 자체는 원자적 compare-and-swap이 아니므로 관측 이후의 변화까지 막는다고 주장하지 않는다.

검증: main의 실제 restoreStep으로 도착 → 원래 위치에서 다시 move를 반환하는 상태를 직접 재현했다. 후보의 실제 JS 모듈 및 기존/신규 테스트 함수 16개를 V8 간이 assertion harness로 실행해 모두 통과했다. Qt 회귀 2개, Rust fake backend 회귀 1개 추가. Node/Qt 전체 suite, Rust compile/test, 실제 Niri/Hyprland·출력 hotplug는 이번 환경에서 실행하지 못했다. CI와 실세션 검사 필요. 외부 코드/의존성 없음.
