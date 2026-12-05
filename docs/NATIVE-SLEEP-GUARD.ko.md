# Rust 네이티브 외부 절전 감시 (실험)

이 모드는 독립 Wayland 관리 세션의 외부 절전 준비를 swayidle 또는 Python 이벤트 감시기 없이
Rust와 logind D-Bus로 시험하기 위한 명시적 CLI이다. 자동 시작하지 않으며 기존 잠금·절전 버튼,
Plasma 및 KWin을 변경하지 않는다.

## 실행

테스트 장비의 새 관리형 Wayfire/Labwc/Hyprland/Niri 세션 내부에서 Rust 데몬을 빌드한 뒤 실행한다.
실행 전 swaylock이 `--ready-fd`를 지원하는지와 compositor가 session-lock을 지원하는지 확인한다.
다른 idle manager/절전 감시기를 중지하고, Python sleep guard를 켠 프로필과 병용하지 않는다.
복구 TTY를 준비한다.

    "${MARSHMALLOW_DAEMON:-marshmallow-daemon}" --native-sleep-guard

MARSHMALLOW_STANDALONE=1, 지원 compositor, Wayland display 및 관리 supervisor 소켓이 필요하다.
실제 프로세스 PID의 활성 로컬 logind 세션을 확인한다. KWin, 원격/비활성 세션, root,
다른 잠금 도구를 명시 선택한 세션은 지원하지 않는다. stdout은 JSON Lines 상태 레코드다.
Ctrl-D(stdin EOF) 또는 stdin 한 바이트로 감시를 종료한다. 잠금 프로세스가 이미 실행 중이면
종료 시에도 강제로 종료하지 않는다. 강제 종료 후 남은 감시 예약 소켓은 자동 삭제하지 않으므로
새 관리 세션을 시작하여 다시 시험한다.

## 동작

- logind 고유 소유자와 실제 세션 경로를 고정한다. 초기 조회 전에 소유자/서비스 신호를 구독한다.
- 관리 소켓 경로·소유권·권한·peer UID·probe 응답을 확인하며 같은 관리 세션의 중복 native
  guard를 거절한다.
- 실행하는 동안 Python sleep guard의 단일 실행 잠금(관리 디렉터리의 `sleep-guard.lock`)을
  함께 점유한다. 두 감시기 중 먼저 시작한 쪽만 동작하고 나중 쪽은 `unavailable`(Python은
  오류 종료)로 거절되므로 같은 세션에서 두 inhibitor와 두 잠금 요청이 동시에 생기지 않는다.
  `MARSHMALLOW_SLEEP_GUARD=1` 환경에서도 시작하지 않는다.
- logind가 제공하는 InhibitDelayMaxUSec에서 250 ms 여유를 빼고 최대 3초의 콜백 예산을
  정한다. 초기 절전 준비 상태 또는 예산이 없으면 inhibitor를 요청하지 않는다.
- Inhibit("sleep", ..., "delay")의 반환 FD는 Rust가 소유한다. 절전·종료·덮개 정책을
  변경하는 메서드를 호출하지 않는다.
- PrepareForSleep(true)에서 유효한 lease만 한 번 사용한다. 현재 세션을 재확인하고,
  고정 인자의 foreground swaylock이 익명 파일에 기록하는 준비 신호와 생존 여부를 확인한다.
  잠금 준비가 늦거나 실패해도 FD를 해제하고 잠금 프로세스를 강제 종료하지 않는다.
- PrepareForSleep(false)에서 기존 세션에만 새 lease를 획득한다. 중복 신호에는 재획득하지
  않는다. 세션 소속 변경, 비활성화, logind 소유자 교체, 종료 준비, 소켓 오류 시 감시를 종료한다.
  5초마다 보조 세션 검증을 수행하며 누락된 절전 시작 신호를 발견하면 lease를 해제한다.

상태: `armed` (지연 FD 획득), `lock-confirmed` (관측한 준비 신호와 살아 있는 자식),
`lock-unconfirmed` (제한 내 확인 실패), `unavailable` (감시 종료), `cancelled` (stdin 종료).
이 상태들은 실제 인증 또는 모든 출력의 보안 보증이 아니다.

## 제한

logind delay inhibitor는 제한 시간까지 절전을 늦출 뿐, 실패 시 절전을 막지 못한다.
InhibitDelayMaxUSec는 설정된 상한이지 남은 실제 시간은 아니며 다른 클라이언트, 신호 전달
지연 및 OS 스케줄링에 따라 실제 사용 시간이 줄어들 수 있다. 절전 요청이 이미 진행 중인
상황에서는 새 inhibitor를 획득하지 않는다. LockedHint를 잠금 완료의 증거로 사용하지 않는다.
일반 수동 잠금과 중복될 수 있으며 다른 idle manager와 동시에 사용하지 않는다.
swaylock 사용자 설정은 이 모드에서만 무시하고 고정 색상을 사용한다. 실제 compositor,
PAM, logind inhibitor 정책, 다중 출력 및 절전 복귀는 실기기 검증이 필요하다.
자동 시작과 기존 Python guard 대체는 해당 검증 이후의 범위이다.

참고: https://systemd.io/INHIBITOR_LOCKS/ · https://man.archlinux.org/man/swaylock.1
