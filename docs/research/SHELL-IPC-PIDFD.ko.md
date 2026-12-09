# 셸 IPC 자식 종료의 이벤트 기반 대기

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. org.marshmallow.Shell의 단일 bounded worker는 qs ipc 명령을 실행한 후 10ms마다 try_wait + sleep을 반복한다. 짧은 실행에도 다음 tick까지 결과가 지연되고 긴 실행은 대기 중 반복 wakeup이 발생한다. Linux pidfd_open + poll로 직접 소유한 자식의 종료 이벤트를 대기하고 동일 Child::try_wait로 exit status를 수거한다. pidfd 실패는 기존 polling 폴백, EINTR은 남은 deadline으로 재시도, timeout/error는 기존 kill+wait, 재실행 없음. FIFO/큐 상한/3초 총 deadline/실패 메시지/allowlist 유지. pidfd는 OwnedFd로 정리된다.

## 실제 OS fixture (Rust가 아닌 Linux CPython)
Linux 6.18.64, os.pidfd_open 및 select.poll 지원. 동일한 sleep child를 20회 교차(1회 warmup), spawn 완료 후 대기만 측정. median:
| child sleep | 기존 10ms polling | pidfd | 대기 probe 수 |
|---|---:|---:|---:|
| 0ms | 10.099ms | 0.868ms | 2→1 |
| 25ms | 30.296ms | 26.006ms | 4→1 |
| 105ms | 111.225ms | 106.144ms | 12→1 |

이 probe count는 Python poll/try_wait 호출 수이지 전체 syscall/wakeup count 아님. 실제 Rust binary/qs UI/OS 전력은 측정 전. 신규 Rust 회귀에서 정상·비정상 종료, timeout/kill/reap, 강제 fallback, 이미 종료된 child 검사. CI에서 `cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml compare_shell_child_wait -- --ignored --nocapture`를 실행하여 실제 production helper 두 경로를 각각 20회 교차 비교. 로컬 Rust toolchain 없음. 
