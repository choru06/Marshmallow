# Mallow Compat — 메모리·전력·런타임 수명

2026-12-04 · Phase 0.1, 설계 및 읽기 전용 자원 조언

## 목표 및 기존 PR 계약

호환 엔진의 설치 수가 상주 프로세스 수를 결정하지 않는다. 앱이 요청될 때만 로드하고 native > 번역 > 컨테이너 > VM의 기본 우선순위를 제공하되, 실제 호환성·작업 완료 에너지에 따라 앱별 추천을 갱신한다. 원격 실행은 네트워크/호스트/디코딩 비용 때문에 자동으로 절전이라고 간주하지 않는다.

- #17 RES-P01~06 및 REC-P01~04의 [자원 압력](https://github.com/choru06/Marshmallow/blob/c05d55dade4b3edebb6cf66c28213b093177adf1/docs/research/RESOURCE-PRESSURE-AND-SCHEDULING.ko.md), [pidfd 수명](https://github.com/choru06/Marshmallow/blob/c05d55dade4b3edebb6cf66c28213b093177adf1/docs/research/PROCESS-SUPERVISION-PIDFD.ko.md)을 사용한다. 별도의 상시 PSI daemon을 만들지 않는다.
- #10 perf_probe 및 그래픽 품질, #13 전원 프로필·keep-awake lease 및 기존 DeviceState/UPower를 사용한다. 셸과 런타임이 각자 전원 정책을 덮어쓰지 않는다.
- #9 RDP, #14 standalone, #15 AI, #16 MallowKit의 소유권·승인·복구 경계를 유지한다. 사용자가 시작하지 않은 앱, 타 계정/외부 서비스, AI의 작업을 임의 종료하지 않는다.

## 엔진 수명과 공유

| 엔진 | 필요한 동안만 | 안전한 종료 조건 |
| --- | --- | --- |
| Linux/Flatpak/Snap/AppImage | 기존 desktop entry/portal/런타임 실행, 공용 라이브러리와 파일 캐시 재사용 | 앱 자체 종료. 외부 package service를 정지하지 않음 |
| Wine | 앱별 격리 prefix, 동일한 버전의 읽기 전용 엔진 바이너리 공유 | 해당 prefix의 wineserver 및 모든 클라이언트 종료 확인. 창이 없다는 이유로 kill 금지. prefix 합치기나 무제한 persistent 금지 |
| Steam/Proton | Steam 관리 환경과 shader cache 재사용 | Steam 다운로드/게임/클라우드 동기화 등 보호. 외부 Steam 프로세스 전체 종료 금지 |
| Waydroid | Android 세션은 한 번만 준비, 앱 간 공유. 앱 종료와 컨테이너 종료 별도 | 앱, 설치, 오디오, 알림/백그라운드 동기화, 외부 세션 등 검증 및 동의. 공유 session은 외부 서비스로 취급. freeze는 CPU 휴면이지 RAM 해제가 아님 |
| QEMU/KVM | 요청 시 VM, 메모리 balloon은 게스트/호스트 지원 시에만 | 정상 guest shutdown 후 host 종료 확인, 스냅샷은 디스크 I/O와 재개 비용 고려. RAM 강제 축소 금지 |
| Box64/FEX | 변환 런타임은 해당 앱에만, 번역 캐시 재사용 | 실제 자식 종료 확인. 성능과 에너지 비용은 아키텍처/앱별 실측 |
| RDP | 요청 시 스트리밍, 기존 #9 | 화면/오디오/네트워크 복구. 원격 OS 종료를 요청하지 않음 |

상태: absent/stopped → starting → ready/active → verified-idle → stop-offered → stopping → stopped. 실패와 unknown은 별도. RuntimeRecord는 runtime identity, generation, owned/exclusive, owner scope, lease count, idle evidence, background work, keep-alive 설정을 포함한다. 사용자 입력이 없다는 것과 작업이 없다는 것은 다르다. 렌더링·설치·파일 저장·다운로드·통화·미디어·알림 등은 작업 lease로 보호한다. lease가 만료됐다고 안전하게 종료 가능하다는 증거는 아니다. 실제 provider의 상태를 다시 확인한다.

Phase 0.1 idle_offer는 합성 입력으로만 위 상태의 조언을 계산한다. 소유권, 전용 scope, 명시적 opt-in, verified idle, lease 0, background_work=false, 사용자가 정한 idle threshold, 절전 또는 지속 압력 모두 만족할 때만 정상 종료 확인 UI를 제안한다. 사용자가 새 앱을 요청하면 제안을 취소한다. 지금은 run과 연결하지 않고 stop 명령을 내리지 않는다.

## 메모리: 관찰 → 조언 → 제한적 적용

1. Host MemAvailable을 확인하되 page cache를 누수로 보지 않는다. process PSS(공유 메모리 비례 배분), 소유 cgroup memory.current/memory.peak/memory.stat, swap, memory.events를 각각 기록한다. PSS와 cgroup 값을 합산하지 않는다. GPU VRAM/UMA는 별도.
2. 같은 엔진의 cold start/warm start를 구별하고 앱별 실제 추가 피크와 현재 가용량을 비교한다. 측정하지 않은 앱의 피크 숫자는 unknown. cgroup 한계와 동시 실행 예약도 나중에 반영한다. 부족하면 기존 작업의 저장/종료, 무거운 환경 시작 취소, native 대안 또는 원격 실행을 사용자에게 제안한다. 기존 작업을 죽이지 않는다.
3. systemd user transient scope에서 마시멜로가 직접 시작하고 소유권이 확인된 작업 그룹만 대상으로 CPUWeight/IOWeight를 선택 적용한다. Steam/Waydroid/Flatpak의 기존 공유 service가 다른 cgroup에 있을 수 있으므로 scope wrapping만으로 추적한다고 주장하지 않는다. user manager와 controller 위임·기능·계층을 검증한다. GPU 제한이 아니다.
4. memory.low/high는 best-effort 보호/reclaim·throttle, memory.max는 OOM 가능 최종 안전선. 고정 백분율·자동 hard cap은 기본 금지. memory.high 역시 렌더러/게임/스왑 성능을 악화시킬 수 있다. #17의 PSI hysteresis 기준은 연구용이며 실제 데이터로 보정한다.
5. 배포판이 이미 구성한 zram/zswap을 존중. 압축은 CPU와 RAM을 사용한다. 두 방식의 중복 활성화, swapoff, drop_caches 등 시스템 전역 조작은 하지 않는다. 용량과 정책은 실기기 측정 후 배포판 수준에서 검토.

읽기 전용 CLI (수치 1500/512는 사용자가 입력한 산술 예시이며 앱 측정값이 아님):

    python3 -B -m apps.compat budget
    python3 -B -m apps.compat budget --peak-mib 1500 --reserve-mib 512

MemAvailable 2000 MiB라면 2012 MiB 필요, margin -12 MiB, 경고. 정보 또는 estimate/reserve가 없으면 unknown. 실행 허가/차단을 하지 않으며 cgroup 한계, PSI, GPU 및 배터리는 아직 읽지 않는다. 상주 서비스, polling, cgroup write 없음.

## 전력: 평균 W가 아니라 작업의 실제 에너지까지

- 기본 절전: 부팅 시 엔진/AI 모델 자동 실행 안 함. 숨은 앱 센터의 timer/thumbnail/animation 정지, OS 이벤트 기반 상태 변경, 열린 진단 화면에서만 제한된 polling. CPU wakeup/네트워크 주기 감소.
- Battery saver: 지원되는 OS power profile을 사용자가 선택. 유휴 런타임 종료 제안, 불필요한 백그라운드 업데이트/셰이더 컴파일을 AC로 연기할 수 있는 upstream 옵션 검토. foreground 알림/미디어/사용자 작업을 보호. 그래픽 품질/주사율은 OS가 지원하고 사용자가 선택한 경우에만 조정. DRM/VRR/패널 주사율 변경은 compositor와 기존 #10/#13 정책 조율.
- Balanced: 앱 기본 정책과 native 최적 경로. 불필요한 중복 FPS limiter/스케줄러 금지.
- Creator: 사용자가 선택한 렌더러와 GPU를 보호, 백그라운드 작업만 우선순위 조정. CPU/GPU 클럭 제한은 작업을 더 오래 실행해 에너지를 늘릴 수 있으므로 작업 완료 Wh를 비교. Blender renderer/출력 품질은 임의 변경 금지.
- Game: Steam/Gamescope 등 기존 FPS limiter를 하나만 사용, 사용자가 허용한 30/40/60 FPS 등 목표 비교; 주사율·VRR은 실제 지원 시만. dGPU를 사용하지 않을 때 runtime PM 가능 여부 조사. 펜/IME 및 HiDPI 검증 유지.
- UPower EnergyRate(W), Energy/Full(Wh), OnBattery, 기존 power-profiles-daemon API 활용. 값 없음/충전 중/기기 교체/측정 불일치는 unknown. 열·팬·충전·화면·무선·GPU를 포함한 기기 전체 소비로 측정. 전력 프로필을 바꿨다가 사용자가 이후 바꾼 설정을 덮어쓰지 않는다.

산술 예시: 가용 에너지 50 Wh에서 평균 5 W이면 이상적인 10시간, 8 W이면 6.25시간, 12 W이면 약 4.17시간. 실제 배터리 건강/밝기/작업/온도에 따라 변하며 보장값 아님. 20 W로 30분 작업=10 Wh, 15 W로 45분 작업=11.25 Wh: 순간 소비전력이 낮아도 동일 작업 완료 에너지는 더 클 수 있다.

## 검증과 출시 gate

기존 #10 측정 도구 및 #17 RES-01을 연계한다. 동일 장치/드라이버/화면 밝기/Hz/배터리 상태/온도/앱 버전/입력으로 baseline과 비교군 최소 3회; median 및 범위. 4/8/16/32 GiB 장치, iGPU/dGPU, x86/ARM, AC/배터리 분리. 숫자는 목표 또는 테스트 조건이며 측정 결과가 아니다.

| 시험 | 목표 |
| --- | --- |
| 미사용 엔진 설치 전후, 10분 유휴 | 엔진별 신규 상주 프로세스 0; shell 증가 PSS 10 MiB 이하 및 idle 추가 CPU 0.2% of one core 이하를 초기 후보 gate로 검토 |
| RAM 피크, cold/warm, 100회 반복 | cgroup/PSS/VRAM 및 종료 후 안정값 기록, 앱 데이터 유실 0, 남은 소유 프로세스 누수 0 |
| 4/8 GiB 압력, Windows/Android 동시 | 메모리 압박 시 조언·상태 확인, OOM/crash/데이터 유실 없는 안전한 동작 목표 |
| 30분 유휴 전력 A/B | 평균 W 및 wakeups 비교, 초기 목표는 엔진 설치 전 대비 0.2 W 이하 추가 평균 소비; 장치 계측 분해능과 반복 오차 반영 |
| 게임/창작 앱 | FPS/frame p95/p99, 렌더 완료 시간, Wh/작업, 배터리 시간. 같은 작업 품질 유지, foreground 성능과 절전 효과 trade-off 기록 |
| Suspend/resume, 8h/24h | stale lease/generation, 종료 제안 경합, 외부 프로세스/사용자 설정 보존, CPU/FD/PSS 누수 점검 |

Phase 0.1에서는 단위 테스트 및 read-only host memory 조회만 검증한다. 실기기 power/CPU/VRAM/PSI, 실제 scope와 Waydroid session, sleep/restore, UI, 정책 적용은 미구현 및 미검증. 기존 전체 CI의 무선 상태 회귀는 이 PR 범위 밖. 수치 목표는 실측을 통해 조정한다.

## 공개 계약

- https://docs.kernel.org/admin-guide/cgroup-v2.html
- https://docs.kernel.org/accounting/psi.html
- https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html
- https://docs.kernel.org/admin-guide/blockdev/zram.html
- https://docs.kernel.org/admin-guide/mm/zswap.html
- https://docs.waydro.id/usage/waydroid-command-line-options
- https://manpages.debian.org/bookworm/wine/wineserver.1.en.html
- https://upower.freedesktop.org/docs/Device.html
- https://upower.pages.freedesktop.org/power-profiles-daemon/
