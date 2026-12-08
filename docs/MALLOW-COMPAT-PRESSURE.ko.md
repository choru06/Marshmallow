# Mallow Compat — Phase 1 자원 압력 진단 기반

백업/복원 #503과 독립적인 읽기 전용 모듈. 기존 budget은 호스트 MemAvailable만 확인하므로 Linux cgroup v2의 보이는 메모리 상한과 PSI를 함께 확인한다.

    python3 -B -m apps.compat.pressure
    python3 -B -m apps.compat.pressure --peak-mib 1500 --reserve-mib 512

peak/reserve는 사용자 추정 또는 별도 실측값이며 엔진별 고정값이 아니다.

## 관측 계약

- /proc/self/cgroup의 0:: 경로 및 /proc/self/mountinfo의 /sys/fs/cgroup cgroup2 root=/를 확인한다. 모호하거나 subtree mount, 하위 mount, 비표준 레이아웃은 unsupported. cgroup namespace가 숨긴 상위 제약은 알 수 없다. 다른 PID/임의 scope 경로를 입력받지 않으며 진단 프로세스의 cgroup을 앱 소유 scope로 간주하지 않는다.
- visible ancestor 각각의 memory.current/max/high를 읽고 유한 상한에서 사용량을 뺀 최솟값을 계산한다. 상위 그룹의 형제 작업 사용량도 포함된다. max와 high는 서로 다르며 high는 reclaim/throttle 기준이지 OOM hard cap이 아니다. 음수 여유량은 보존한다. max 문자열은 unlimited, 누락/잘못된 값은 unknown. 실제 root에서 memory controller 파일 모두 없는 경우는 보이는 root의 한도 미설정으로 취급한다. 유한한 상한이 없으면 margin은 null이지 무한한 실제 RAM을 보장하지 않는다.
- leaf memory.peak, memory.swap.current/max, memory.events를 별도 출력. peak는 해당 cgroup의 누적 피크이지 이번 실행의 피크가 아니다. 이벤트 카운터는 누적값이고 oom_kill 증가 여부는 시계열 비교 필요. RAM과 swap/PSS/VRAM을 합산하지 않는다.
- 시스템 CPU/memory/IO PSI와 현재 cgroup memory.pressure의 some/full avg10/60/300(%) 및 누적 total(마이크로초)을 읽는다. CPU system full은 커널에서 의미가 없거나 구버전에서 누락될 수 있다. PSI는 압박으로 작업이 정체된 시간이지 사용률이 아니다. 단일 샘플에서 지속 압력이나 자동 종료 필요를 확정하지 않는다.
- known host availability 및 visible hard margin의 최솟값으로 부족 경고를 낼 수 있다. 불완전한 정보는 충분한 여유를 증명하지 않으며, visible-estimate-only도 실행 허가가 아니다. memory.high는 별도 표시. advisory_only=true, launch_allowed=null, automatic_action=null. 다른 cgroup에서 실행되는 Waydroid/Steam 등의 RAM 한도를 추론하지 않는다.

## 안전/성능

고정 pseudo-file 읽기(64KiB, mountinfo 1MiB), 최대 64계층, nofollow/nonblock, directory FD 상대 접근과 device/identity 및 membership/mount 전후 확인. 데이터는 시간차 관측이며 원자적 snapshot은 아니다. 같은 mount namespace에서의 A→B→A 이동, 일부 동시 계측 변화와 숨겨진 상위 그룹을 검출한다고 주장하지 않는다. cgroup 경로/프로세스 명령행/원시 mountinfo를 출력하지 않는다. 비ASCII proc 출력, 특수 경로/권한 실패 등은 지원하지 않음/unknown으로 처리한다. 파일 I/O 자체의 시간 한도는 없다.

별도 데몬, polling, cgroup 생성/쓰기, limit 변경, memory.reclaim, swapoff, kill, freeze, 전원 프로필 변경 없음. 향후 소유 scope 및 lease 검증 후 시계열/압력 hysteresis/전력 실측에 연결한다. 실제 전력 및 GPU 측정은 이번 범위 밖이다.

## 검증

합성 cgroup fixture에서 상위 제한 및 형제 그룹 사용량, unlimited/missing, 음수 margin, 엄격한 PSI/이벤트 숫자, mount/membership 변경과 링크 거부, 불완전 정보 경고, CLI JSON을 검증한다. 일반 파일 fixture는 실제 커널 cgroup 위임/전력 실험을 대체하지 않는다.

커널 계약:
- https://docs.kernel.org/admin-guide/cgroup-v2.html
- https://docs.kernel.org/accounting/psi.html
