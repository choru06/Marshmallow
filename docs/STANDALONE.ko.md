# 독립 Wayland 셸 전환 — Phase 0

기준: main @ 4c5c224 (2026-12-03). 기존 Plasma 세션은 계속 기본 경로로 유지한다.
이번 변경은 별도의 실행 가능한 읽기 전용 프로토타입이다. 기존 QML, 설치 및
알림 소유권은 변경하지 않는다.

## 결정

- Quickshell UI 유지. 첫 실험 대상은 Hyprland; Niri와 Labwc는 후속 어댑터.
- 데몬 언어 미확정: Python 3.9+ asyncio/표준 라이브러리로 먼저 프로토콜을 검증한다.
  Rust/C++로 교체하더라도 버전 1 JSON Lines 계약을 유지한다.
- KWin/Plasma 기존 경로는 롤백 기준이다. KWin-only 세션 지원은 아직 구현되지 않았다.
- Python 프로토타입은 native UNIX socket으로 Hyprland 이벤트를 구독한다.
  idle 폴링, hyprctl, subprocess는 사용하지 않는다. 연결 실패 시 최대 8초
  백오프로 재시도한다. 동일 스냅샷은 재전송하지 않는다.
- 창 제목은 현재 전송하지 않는다. 창 ID는 compositor session scoped opaque ID이며
  다른 세션에 보존하지 않는다. 창 목록과 활성 창/출력만 지원한다.
  최대화/최소화/창 이동/타일링/캡처 기능은 구현되지 않았다.
- j/clients, j/monitors, j/activewindow 조회는 원자적이지 않으며 이후 이벤트로 보정한다.
  기존 KWin per-output visibility 계약과 동일하다고 가정하지 않는다.

## 실행

Hyprland 세션에서 (설치나 세션 종료 없이):

    python3 -B companion-shell/standalone/daemon.py

자동 감지 대신 명시적으로:

    MARSHMALLOW_COMPOSITOR=hyprland python3 -B companion-shell/standalone/daemon.py

KWin, Niri, Labwc 및 unknown은 adapter-unimplemented 상태를 반환하고 종료한다.
프로토콜: version=1, backend, ok, windows, outputs, capabilities; 실패는 error.
stdout은 JSON Lines 전용이다. UI 연결 시 실패/종료에서 스냅샷을 폐기해야 한다.

## 검증

    python3 -B tests/test_window_state_feed.py
    python3 -B tests/test_ci_coverage.py

실제 Hyprland에서 창 열기/닫기, 포커스 변경, 작업공간 이동, 모니터 연결,
compositor 종료/재시작 및 idle CPU를 검증해야 한다. 성능 수치는 실측 전에는
보장하지 않는다. 기존 Plasma에서 shell_smoke.py도 수행한다.

## 후속 순서

1. WindowBackend의 QML consumer를 기존 ActiveWindowMonitor/KWinWindowFeed와
   분리하고 백엔드 capability에 따라 dock/Windows/PairingPanel을 연결한다.
   org.kde.taskmanager의 정적 import는 독립 경로에서 로드하지 않도록 분리한다.
2. SessionBackend/CaptureBackend의 인터페이스 및 안전한 동작 확인 시트를 설계한다.
   grim/slurp/portal은 기능 감지 후 사용; 기존 PNG 검증 및 취소 로직을 유지한다.
3. DeviceState/VolumeState에서 이벤트 기반 NetworkManager/BlueZ/UPower/PipeWire
   구독을 검증하고 bridge.py의 CLI 호출을 단계별로 제거한다.
4. SurfaceShadow.qml의 GPU 효과를 비교 측정하고 저사양 fallback을 유지한다.
5. 독립 세션 패키징: notification ownership, session lock, portal, fcitx5,
   display/rotation, XWayland, GTK/Qt theme 적용을 검증한다.
6. Niri/Labwc 어댑터와 기능별 회귀 테스트를 추가한다.

IPC 참고: https://wiki.hypr.land/ipc/
