# 독립 Wayland 셸 전환 — Phase 1 — Rust

기준: main @ 4c5c224 (2026-12-03). 기존 Plasma 세션은 계속 기본 경로로 유지한다.
Rust 데몬과 opt-in QML 창 상태 연동을 추가한다. 기본 Plasma 실행 경로,
설치 및 알림 소유권은 유지한다. 독립 로그인 세션은 아직 아니다.

## 결정

- Quickshell UI 유지. 첫 실험 대상은 Hyprland; Niri와 Labwc는 후속 어댑터.
- 상주 데몬은 Rust로 확정. Python Phase 0 프로토타입은 계약 비교용으로만 남긴다.
  Rust 표준 라이브러리와 serde_json으로 버전 1 JSON Lines 계약을 유지한다.
- KWin/Plasma 기존 경로는 롤백 기준이다. KWin-only 세션 지원은 아직 구현되지 않았다.
- Rust 데몬은 native UNIX socket으로 Hyprland 이벤트를 구독한다.
  idle 폴링, hyprctl, subprocess는 사용하지 않는다. 연결 실패 시 최대 8초
  백오프로 재시도한다. 동일 스냅샷은 재전송하지 않는다.
- 창 제목은 현재 전송하지 않는다. 창 ID는 compositor session scoped opaque ID이며
  다른 세션에 보존하지 않는다. 창 목록과 활성 창/출력만 지원한다.
  최대화/최소화/창 이동/타일링/캡처 기능은 구현되지 않았다.
- j/clients, j/monitors, j/activewindow 조회는 원자적이지 않으며 이후 이벤트로 보정한다.
  기존 KWin per-output visibility 계약과 동일하다고 가정하지 않는다.

## 실행

Hyprland 세션에서 (설치나 세션 종료 없이):

    cargo build --locked --release --manifest-path companion-shell/standalone/rust/Cargo.toml --target-dir build/standalone-rust
    build/standalone-rust/release/marshmallow-daemon

자동 감지 대신 명시적으로:

    MARSHMALLOW_COMPOSITOR=hyprland build/standalone-rust/release/marshmallow-daemon

기존 셸에서 읽기 전용 창 상태 연동을 실험하려면 (Hyprland 세션에서):

    MARSHMALLOW_DAEMON="$PWD/build/standalone-rust/release/marshmallow-daemon" MARSHMALLOW_STANDALONE=1 companion-shell/start.sh --run

MARSHMALLOW_DAEMON으로 실행 파일 경로를 지정한다 (또는 PATH에 marshmallow-daemon을 설치한다).
빌드 출력은 배포 파일 트리 밖의 build/에 둔다. 이 모드는 앱 ID, 창 개수,
활성 앱/출력만 연동하며 활성화·닫기·분할은 미지원이다. 창 전환 대신 새 인스턴스를
자동 실행하지 않는다. KDE 관련 다른 bridge 서비스는 아직 남아 있다.

KWin, Niri, Labwc 및 unknown은 adapter-unimplemented 상태를 반환하고 종료한다.
프로토콜: version=1, backend, ok, windows, outputs, capabilities; 실패는 error.
stdout은 JSON Lines 전용이다. UI 연결 시 실패/종료에서 스냅샷을 폐기해야 한다.

## 검증

    cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml --target-dir build/standalone-rust
    node --test tests/test_standalone_logic.js
    python3 -B tests/test_window_state_feed.py
    python3 -B tests/test_ci_coverage.py

실제 Hyprland에서 창 열기/닫기, 포커스 변경, 작업공간 이동, 모니터 연결,
compositor 종료/재시작 및 idle CPU를 검증해야 한다. 성능 수치는 실측 전에는
보장하지 않는다. 기존 Plasma에서 shell_smoke.py도 수행한다.

## 후속 순서

1. WindowBackend의 읽기 전용 QML consumer 분리 완료. 다음은 창 활성화/닫기와
   Windows/PairingPanel 명령을 capability 기반으로 연동하는 작업이다.
2. SessionBackend/CaptureBackend의 인터페이스 및 안전한 동작 확인 시트를 설계한다.
   grim/slurp/portal은 기능 감지 후 사용; 기존 PNG 검증 및 취소 로직을 유지한다.
3. DeviceState/VolumeState에서 이벤트 기반 NetworkManager/BlueZ/UPower/PipeWire
   구독을 검증하고 bridge.py의 CLI 호출을 단계별로 제거한다.
4. SurfaceShadow.qml의 GPU 효과를 비교 측정하고 저사양 fallback을 유지한다.
5. 독립 세션 패키징: notification ownership, session lock, portal, fcitx5,
   display/rotation, XWayland, GTK/Qt theme 적용을 검증한다.
6. Niri/Labwc 어댑터와 기능별 회귀 테스트를 추가한다.

IPC 참고: https://wiki.hypr.land/ipc/
