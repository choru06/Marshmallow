# 독립 세션 데몬·시스템 서비스·미디어/캡처 PR 기록

> [문서 아카이브 목차](README.ko.md) · [공개 기술 연구 목차](../research/README.ko.md) · 통합 항목: **34건**

`companion-shell/standalone/` Rust 데몬, D-Bus 브리지, 잠금·절전, 오디오·Wi-Fi·블루투스·장치·화면 캡처·녹화 관련 PR 설계·검증 메모 통합본입니다.

## 수록 항목

| 원본 파일명 | 요약 제목 |
| --- | --- |
| `AUDIO-DETAIL-SELECTION-RETIREMENT.ko.md` | 상세 오디오 믹서 기본 장치 선택의 publication 경계 |
| `AUDIO-DEVICE-SELECTION-TRANSACTION.ko.md` | Audio device selection transaction |
| `AUDIO-SPECTRUM-COST.ko.md` | 실시간 오디오 분석 반복 비용 |
| `AUTO-LOCK-IDLE-DISPATCH.ko.md` | 자동 잠금: 유휴 관측과 dispatch의 수명 경계 |
| `BRIDGE-BOUNDED-CLI-OUTPUT.ko.md` | 공통 셸 CLI 출력 경계 |
| `BRIDGE-CLI-TEST-ISOLATION.ko.md` | Bridge CLI test isolation |
| `BRIDGE-ELAPSED-DEADLINE.ko.md` | 공통 CLI의 절전 포함 deadline 및 회수 경계 |
| `BT-PAIRING-CONTROL-INGRESS.ko.md` | Bluetooth 페어링 control 경로의 관측 분리 |
| `CAPTURE-LAUNCH-PUBLICATION.ko.md` | 캡처 실행 예약과 실제 dispatch의 수명 경계 |
| `CAPTURE-PRIVATE-PUBLICATION.ko.md` | 일반 화면 캡처의 완성 파일 게시 경계 |
| `DAEMON-BOUNDED-RECORD-OUTPUT.ko.md` | Rust 데몬 JSON 출력의 복제·메모리 경계 |
| `DEVICE-MUTATION-LEASE-RESERVATION.ko.md` | Shared device mutation lease reservation |
| `DEVICE-READ-QUEUE-RESERVATION.ko.md` | 공유 기기 상태 read queue의 원자적 소비 |
| `DEVICE-SIGNAL-INGRESS.ko.md` | 장치 관측 이벤트의 불필요한 D-Bus 전달 및 재조회 제거 |
| `IDLE-INHIBIT-MONOTONIC.ko.md` | 화면 유휴 억제: 단조 경과시간 계약 |
| `LOCK-REGISTRY-BYTE-BUDGET.ko.md` | Wayland lock capability registry byte budget |
| `LOCK-ROUTER-DISPATCH-IDENTITY.ko.md` | LockRouter: exact provider dispatch ownership |
| `LOCK-UNLOCK-GENERATION.ko.md` | Lock authentication: final unlock generation |
| `POWER-POLICY-ACQUISITION-INTENT.ko.md` | 전원 정책: 전환과 공유 mutation lease의 원자성 |
| `PROCESS-COLD-GPU-OVERLAP.ko.md` | 시스템 모니터 선택 GPU 계측의 초기 스캔 직렬화 제거 |
| `PROCESS-CPU-READ-BOUNDARY.ko.md` | CPU aggregate observation elapsed boundary |
| `PROCESS-FIXTURE-PID-20261210.ko.md` | Process fixture PID 계약 복구 |
| `PROCESS-QUERY-PARTITION.ko.md` | 프로세스 검색의 구조화된 후보 작업 절감 |
| `PROCESS-REFRESH-START.ko.md` | 프로세스 갱신 시작 실패와 관측 소유권 |
| `PROCESS-TREE-BUDGET.ko.md` | 확장 프로세스 트리의 표시 예산 기반 정렬 |
| `RECORDING-PINNED-PUBLICATION.ko.md` | Native recording: descriptor-bound publication |
| `RECORDING-RESULT-DISPATCH.ko.md` | 녹화 결과의 검사·재생 명령 소유권 |
| `RECORDING-RESULT-PREOPEN-INODE.ko.md` | Recording result: regular inode before I/O |
| `RECOVERY-SNAPSHOT-VIEW-LIFETIME.ko.md` | Recovery snapshot view lifetime |
| `REMOTE-LAUNCH-RESERVATION.ko.md` | 원격 데스크톱 시작 취소와 payload 소유권 |
| `REMOTE-PROBE-PUBLICATION.ko.md` | RDP 프로필 탐색 완료와 변경 결과의 소유권 |
| `VOLUME-DEFAULT-LIFETIME.ko.md` | 기본 오디오 장치 생명주기 확인 |
| `WIFI-JOIN-CLEANUP-IDENTITY.ko.md` | Wi-Fi 실패 정리의 시도 UUID 경계 |
| `WIFI-JOIN-PREFLIGHT.ko.md` | 보안 Wi-Fi 연결 준비의 bounded concurrent D-Bus 조회 |

---

## `AUDIO-DETAIL-SELECTION-RETIREMENT` — 상세 오디오 믹서 기본 장치 선택의 publication 경계

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. VolumeState의 빠른 선택은 이미 non-notifying gate로 장치 retirement를 보호하지만 AudioDeviceState의 상세 선택은 pending/message/timer를 게시하고 그 뒤 PipeWire preference를 씁니다. 동기 property signal 중 장치 제거/재등장, nested selection 또는 provider의 현재 default 변경 시 폐기된 선택이 실행될 수 있습니다. #1604 이름/검색 개선과 별도입니다.

입력·출력별 gate, 실제 live object revalidation 및 transient retirement. 이미 target이 관측되면 중복 write 없이 완료, 같은 방향의 nested selection/cleanup reentry 거부. 반대 방향은 독립 진행. 기존 pending 교체, timeout 확인, 실제 장치 확인 후 current 표시, virtual filter 유지. [Quickshell Pipewire](https://quickshell.org/docs/v0.3.2/types/Quickshell.Services.Pipewire/Pipewire/)의 preferred default는 요청이고 관측 default는 별도임. 외부 변경 이후의 native provider write를 취소하는 기능은 아님.

V8 기존/신규 실제 production QML functions 10 tests/95 assertions. Qt regression 추가(미실행), 실제 PipeWire/Bluetooth hotplug 미검증.

## `AUDIO-DEVICE-SELECTION-TRANSACTION` — Audio device selection transaction

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. AudioDeviceState의 pending/message/timer 변경은 동기 QML signal을 발생시킨다. 기존 check/clear는 아직 preference write가 시작되지 않은 요청을 폐기할 수 있고 기존 select는 이후 분리된 node에 write하거나 nested selection의 timer를 덮는다. 방향별 non-notifying gate 및 immutable request identity, 관측된 node loss의 비가역 retirement, timer 정리 후 pending 해제를 적용. 다른 방향은 동시 작업 가능, 일반적인 후속 선택은 여전히 이전 요청을 교체 가능. 기존 VolumeState의 quick selection 정책을 상세 panel의 독립 경계에 적용. #1604 표시 이름 변경과 별개이며 AudioDeviceLogic 변경 없음.

실제 QML 함수 V8 harness 기존 8 pass/3 fail → 후보 11 pass/0 fail, 88 assertions. Qt fixture 1개 추가. Qt/실 PipeWire 미실행; Node 전체 미실행. Draft.

## `AUDIO-SPECTRUM-COST` — 실시간 오디오 분석 반복 비용

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 스펙트럼 worker는 24kHz mono PCM의 800 sample/frame, 6×5 Goertzel probe(초당 720,000 recurrence)를 처리한다. 완전 디지털 무음에도 같은 계산을 하고 30Hz 동일 JSON을 전송한다. QML SpectrumState는 동일한 양자화된 frame을 이미 무시하며 heartbeat를 요구하지 않는다.

- 디지털 무음에서 probe 계산을 생략하되 peak/bar decay 동일 유지. nonzero(1 LSB 포함)는 일반 계산.
- 동일 band의 독립 probe를 sample loop 안에 배치해 compiler vectorization을 허용한다. 각 probe의 산술 순서/계수/최대값/스무딩 유지, unsafe/SIMD target 종속 코드 없음.
- 실제 3자리 JSON wire 표현이 직전 성공 publication과 동일하면 write/flush 생략. 초기 프레임·변화 프레임·worker 재실행의 첫 상태 보존. 단, 연속 동일 PCM frame 30개마다 liveness write로 폐쇄된 출력 pipe를 감지한다. 두 64-byte Vec 재사용. 출력 cadence 변경은 내부 QML 소비 경계로 제한.
- 테스트는 기존 process 본문을 그대로 유지한 baseline과 tone/noise/quiet/extrema/decay에서 float bits 비교. 실제 출력 writer에 first/change-only byte equality, write/flush count 확인. 300 silent frame의 300→10 write 및 flush가 목표. stable silence 도중 BrokenPipe가 발생하면 최대 30개의 추가 입력 frame 후 감지하는 회귀를 포함.
- release 모드 CI의 ignored 비교: 동일 프로세스 기준/후보, silence/mixed/active 7회 교차 측정 + 1회 warmup. `cargo test --release --locked --manifest-path companion-shell/standalone/rust/Cargo.toml compare_spectrum_cost -- --ignored --nocapture`.
- 로컬 Rust toolchain 부재; 아직 test/benchmark 미실행. 실제 음원/PipeWire/PulseAudio, CPU/wakeup/전력 측정이 아니며 CI 결과 전 속도 향상 단정하지 않음.

## `AUTO-LOCK-IDLE-DISPATCH` — 자동 잠금: 유휴 관측과 dispatch의 수명 경계

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. AutoLockState.considerLock은 watching/idle을 최초 한 번 확인한 뒤 attempted, worker epoch, message를 게시합니다. QML 동기 property signal에서 inhibition, 사용자 활동, 유휴 기간 또는 session이 바뀌어도 이전 코드가 helper를 시작할 수 있었습니다. 또한 bridge preflight의 time.monotonic 5초는 Linux suspend를 제외하여 resume 후 오래된 idle 관측으로 잠금할 수 있었습니다.

Non-notifying dispatch gate와 관측 generation/분 단위 정책으로 launch 전 publication마다 검사하고, retire는 영구적입니다. 이미 dispatch된 helper는 기존 소유권/보안 계약을 유지하며 이 PR이 취소한다고 주장하지 않습니다. Bridge preflight는 기존 _command_clock(CLOCK_BOOTTIME) 사용, suspend 포함. 기존 session/locker 재검증 및 guard, LockedHint duplicate suppression 유지. [Qt signal semantics](https://doc.qt.io/qt-6/signalsandslots.html), [Linux clock_gettime](https://man7.org/linux/man-pages/man3/clock_gettime.3.html).

V8 production QML 함수 3개 tests/22 assertions, 실제 Qt reentry fixture, Python preflight 경계 테스트(4.999/5/35초) 추가. Python/Qt 전체 실행 미완료. Dispatch 이후 최대 5초 동안의 idle 재검증은 현 IPC 프로토콜에서 지원되지 않으며 별도 후속 과제입니다.

## `BRIDGE-BOUNDED-CLI-OUTPUT` — 공통 셸 CLI 출력 경계

기준 main: 8c1df618aee53ad01af8330087ff28e29db6db86. 기존 bridge.output은 subprocess.run(capture_output=True)로 전체 stdout/stderr를 확보한 뒤 개별 호출자가 크기를 검사했다. 따라서 네트워크/오디오/세션/외장 저장소의 잘못된 응답이 공통 메모리 제한 없이 누적됐다. 새 구현은 stdout/stderr를 동시에 읽고 합산 8 MiB를 넘는 첫 바이트에서 실패한다. 기존 LC_ALL=C, UTF-8 replacement, universal newline, 종료 코드, 직접 자식 소유권 및 기본 timeout 유지. timeout은 파이프와 EOF 이후 대기에 공통 적용. 성공한 작업을 재실행하지 않는다. 프로세스 생성 자체와 커널 D-state 대기, 다른 후손의 종료, Python allocator 및 decoded string까지의 총 RSS 상한은 보장하지 않는다.

로컬 Linux 컨테이너에서 원본 output 함수와 변경 함수만 동일 imports로 추출해 실제 프로세스 테스트 실행: baseline overflow 3 subcases 실패, candidate 6 tests 통과. /usr/bin/head /dev/zero 256 KiB 15쌍, 32 MiB 3쌍 교대 측정(tracemalloc, Python 할당량 중앙값; RSS 아님). 256 KiB 정상: 2.899→2.766 ms, 0.771→0.524 MiB. 32 MiB: 64.829 ms/96.065 MiB 성공→7.139 ms/8.539 MiB 의도된 제한 실패. 후자는 동일한 성공 작업의 속도 비교가 아니다. 시간 값은 환경에 따라 변동. 추출된 함수 fixture 결과이며 실제 Wayland 서비스나 전체 테스트는 아님.

재현:
```sh
python3 -B tests/test_bridge_output_bounds.py
git show 8c1df618aee53ad01af8330087ff28e29db6db86:companion-shell/bridge.py > /tmp/mm-bridge-baseline.py
python3 -B tests/benchmark_bridge_output.py --baseline /tmp/mm-bridge-baseline.py --candidate companion-shell/bridge.py
```
기존 runtime-recovery CI에 회귀 테스트를 추가했다. 실제 장치의 다중 장치/큰 저장소 inventory 및 D-Bus 응답 크기, 전체 CI는 미검증. 기존 #1234의 capabilities 병렬화와 별도 변경이나 bridge.py 통합 시 재검사 필요.

## `BRIDGE-CLI-TEST-ISOLATION` — Bridge CLI test isolation

Baseline a71d92b0f9588771014f91f1316386182dcb86b1; actual #1416 runtime services job 148034110376, 78/79 tests passed, `test_bridge_errors_reach_the_shell_as_json` returned exit 0 instead of 1. The previous test only mocked subprocess.run but production output() uses bounded Popen and quiet() queries real busctl. The notifier's idempotent no-owner path returned success when the runner did not have a Plasma notification owner. This is a fixture defect, not a reason to weaken output bounding or modify notifier policy.

Run the actual bridge.py executable under an isolated PATH/HOME with private busctl wrapper that emits the requested envelope and records every exact argv. It exercises bounded output, D-Bus envelope decode, notifier policy and final CLI JSON/exit. No real systemctl/busctl or desktop action. Cover panel/unmanaged/unreadable errors, already-owned success and standalone refusal before any subprocess. Assert command order, full script payload, return codes, JSON fields and no stderr. Timeout prevents hung fixture.

No production bridge changes. Full CI pending; local Git clone DNS and Qt absent. Do not infer full runtime green from fixture-only validation.

## `BRIDGE-ELAPSED-DEADLINE` — 공통 CLI의 절전 포함 deadline 및 회수 경계

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. #1360 통합 이후에도 monotonic 시간 제한은 suspend를 포함하지 않으며 Popen context exit는 무제한 wait를 수행한다. CLOCK_BOOTTIME 기준 절대 deadline, 최대 250ms 상대 wait, read/EOF/종료/성공 반환 재검증, 직접 자식의 최대 200ms reap 시도로 변경. 기존 8MiB 합산 제한, locale, 오류 형태, 동작 재시도 금지 유지. 커널의 실제 D-state 종료나 process spawn 자체의 hard deadline을 보장하는 것은 아니다. 종료하지 않은 자식은 OS/Popen의 이후 회수에 맡기며 추가 signal/다른 PID 종료를 하지 않는다.

검증: Linux CPython 컨테이너에서 main/candidate output 함수 및 신규 4 test를 추출 실행. baseline 3 failures(ready pipe/EOF 이후 절전 clock, 무제한 context wait), candidate 4/4 통과. 절전/커널 정체는 mock, 정상 UTF-8/시간 초과는 실제 Python 자식 프로세스. 전체 checkout 및 실제 suspend/driver 장애는 미실행.
재현: `python3 -B tests/test_bridge_output_bounds.py` (기존 6 + 신규 4). CI의 기존 runtime recovery 경로 유지.

## `BT-PAIRING-CONTROL-INGRESS` — Bluetooth 페어링 control 경로의 관측 분리

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. `serve`는 모든 요청 뒤 worker.refresh()를 await한다. 이 read는 unique owner 및 GetManagedObjects를 조회하며 4초 deadline이다. pairing flow는 같은 select loop에서 poll되므로 Pair 설치 직후, Confirm/Cancel 및 busy 응답 시에도 전체 조회 동안 진행하지 못한다. discovery는 active pairing 전에 이미 종료되며 모든 다른 대상 작업은 busy다.

- Pair의 fresh managed_objects 대상 검증과 owner/adapter/agent 체크, Pair/CancelPairing/RemoveDevice 등의 실제 쓰기 및 retry 정책은 변경하지 않는다.
- flow가 active일 때 control state와 ack를 먼저 publish하고 전체 장치 목록 조회를 생략한다. 주변 목록의 관측은 pairing 완료 시 한 번 다시 읽고 결과 publication 이전에 갱신한다. 진행 중 주변 목록은 읽기 전용이며 쓰기 권한으로 사용하지 않는다. flow가 없는 기존 discovery/remove/error 경로 그대로.
- 실제 private dbus fixture: discovery 종료 후 Pair에는 fresh authority 조회 1개만(기존 2개), active flow의 busy/confirm에 인위적 1초 GetManagedObjects 응답 지연을 부여해 500ms 안에 각각 ack, 완료 뒤 fresh read 1개 및 성공한 장치가 nearby에서 제거되는지 검증. 기존 private pairing failure/timeout/cancel/agent tests 유지.
- 기존 runtime-recovery의 private_bus_ ignored test 집합에 자동 포함. 재현: `cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml private_bus_pairing_control_does_not_wait_for_object_snapshot -- --ignored --nocapture`.
- 작성 시점 로컬 Rust 부재; 실행 검증은 CI 전 미완료. 실제 Bluetooth hardware, 전력/CPU/latency profile 아님. 4초는 기존 읽기 제한이지 실측 개선폭이 아니다.

## `CAPTURE-LAUNCH-PUBLICATION` — 캡처 실행 예약과 실제 dispatch의 수명 경계

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 기존 startForOutput은 상태/설정 게시 중 재진입과 잠금 상태 변화를 놓칠 수 있고 beginCapture는 phase/command를 게시한 후 한 번만 검사하고 watchdog을 arm합니다. 해당 동기 signal 중 취소·세션 잠금·output 교체가 일어나면 이전 실행이 복원되거나 존재하지 않는 프로세스의 취소 대기 상태가 남습니다.

non-notifying launch gate를 최초 예약과 실제 dispatch에 각각 부여. session/출력/환경의 transient loss를 영구 폐기, exact request 및 화면 객체 확인, timer publication 직후 재검증. 시작 전 취소는 정상 종료 경로로 바로 정리. 실행된 worker의 기존 취소/저장 결과 수명은 그대로 유지. #1699 protocol 및 #1704 file publication과 별도 셸 경계.

V8 기존+신규 production 함수 23 tests/171 assertions 통과, Qt 실제 signal regression 추가(미실행). 실제 Wayland/portal 및 Qt 전체 suite는 미검증.

추가 검토: retry 제거보다 먼저 screen snapshot 확보, 지연 countdown→settling 전환도 같은 gate로 보호, waiting/settling 중 backend loss 즉시 폐기. V8 누적 26개/198 assertions 통과.

두 번째 리뷰: lastClockAt 갱신 이전부터 exact request를 reserve하고 prelaunch output/operation loss의 정리를 gate 소유자에게 위임. V8 누적 28개/210 assertions 통과.

## `CAPTURE-PRIVATE-PUBLICATION` — 일반 화면 캡처의 완성 파일 게시 경계

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 기존 grim/Spectacle 호출은 공개 marshmallow-*.png 이름을 먼저 예약해 빈 파일이나 부분 PNG가 파일 관리자/다른 소비자에 노출됩니다. 실패 cleanup도 경로로 이루어져 저장 폴더가 교체되면 다른 파일을 제거할 수 있습니다. portal 경로에는 별도 원자적 publication이 이미 있지만 일반 캡처는 누락되었습니다.

일반 캡처도 0700 private staging directory + tool 전용 capture.png를 사용합니다. 열린 stage/destination dirfd에 고정해 검증, mode 0600, file fsync 이후 검증된 inode를 no-replace hardlink로 공개. 기존 이름 충돌 시 기존 파일 유지. cleanup은 stage의 알려진 basename 및 일치하는 directory만 대상으로 하며, 공개된 파일은 실패 시에도 제거하지 않습니다. 기존 Spectacle의 inode 교체 허용, grim/slurp 옵션, 사용자 취소, 반환 path/filename 계약 유지. 같은 UID의 악의적 동시 조작에 대한 완전한 원자적 compare-and-swap이나 완전한 crash durability를 주장하지 않습니다.

회귀: 공개 파일 노출 없음, 기존 파일 충돌, folder replacement, 기존 실패/취소 및 hardlink 검증. 로컬 Python 검증 결과 후속 기록. 실제 Spectacle/grim UI, 비표준 filesystem 및 권한 환경 미검증.

추가 리뷰: chmod 이전 path/FD의 전체 signature 재검증 및 selector 완료 직후 취소 검사를 추가했습니다. 실제 파일시스템/하드링크를 사용한 3개 초기 신규 회귀는 로컬 Python 통과, 후속 2개도 별도 실행 기록 예정.

## `DAEMON-BOUNDED-RECORD-OUTPUT` — Rust 데몬 JSON 출력의 복제·메모리 경계

기준: [8c1df618](https://github.com/choru06/Marshmallow/commit/8c1df618aee53ad01af8330087ff28e29db6db86).

#### 관찰 및 선택

창 이벤트의 공통 출력 경로에서 기존 `main.rs`는 dedup에 사용되는 전체 `Value`를 복제한 뒤 sessionEpoch를 넣고 `to_vec`으로 직렬화했다. 8 MiB 검사도 직렬화 이후였다. 창 목록이 크거나 이스케이프가 많은 경우 추가 전체 트리 및 제한을 초과하는 출력 버퍼가 생긴다. 이는 소스에서 확인한 비용이며 실제 세션의 최상위 병목이라는 프로파일 증거는 없다.

새 경로는 원래 스냅샷을 빌려 epoch만 덮어쓰는 SerializeMap 투영을 사용한다. 모든 데몬 레코드는 제한을 적용하는 writer에서 먼저 완성하고, 기존 stdout 잠금/한 줄/flush 및 epoch 활성화 순서를 유지한다. 256 KiB 이하의 창 출력 버퍼는 연결 내에서 재사용하며 그보다 큰 용량은 출력 뒤 해제한다. 재연결 시에는 버퍼를 폐기한다. 백엔드 조회, dedup, JSON 스키마, 액션 검증은 변경하지 않는다. JSON 객체 키 순서는 계약이 아니다. 입력 스냅샷 자체의 메모리나 stdout 대기 시간에 대한 제한은 아니다.

#### 검증 명령

```sh
CARGO_TARGET_DIR=/mnt/d/_Dev/.marshmallow-cargo-target-sa RUSTFLAGS="-D warnings" cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml -- --test-threads=1
CARGO_TARGET_DIR=/mnt/d/_Dev/.marshmallow-cargo-target-sa RUSTFLAGS="-D warnings" cargo test --locked --release --manifest-path companion-shell/standalone/rust/Cargo.toml paired_window_encoding_benchmark -- --ignored --nocapture
```

벤치마크는 기존 clone + to_vec과 실제 후보 encoder를 동일한 합성 창 목록(32/512/4096개)으로 번갈아 실행한다. 41회 × 4건, p50/p95 ns/record, JSON 값 동등성 검사. 시간 합격 임계치는 두지 않는다. 실제 compositor/Wayland IPC, stdout/QML 준비, GPU, RSS/전력은 포함하지 않는다. 실장비에서 창 열기/닫기, 제목 변경, 작업 공간 이동, 재연결 및 다중 출력 조건을 같은 장비에서 측정해야 한다.

#### Wave 4B 통합 검증 (2026-12-09)

HEAD 56349e92의 비동기 창 요청 경로 `window_actions`와 기존 백엔드·세션·재연결 처리를 보존했다. WSL Marshmallow에서 위 경고 오류화 검사로 126개 통과, 0개 실패, 명시적 실행용 36개 ignored를 확인했다. 기본 병렬 실행에서는 기존 `native_sleep_guard::tests::python_guard_lock_is_exclusive_and_private`의 drop 직후 재잠금이 한 번 EWOULDBLOCK으로 실패했고, 단일 테스트 스레드로 전체를 재실행해 통과했다.

release A/B 1개 통과. 같은 WSL에서 합성 창 32/512/4096개 각각의 p50은 baseline 8,000/173,049/1,397,844 ns, candidate 4,979/76,860/631,069 ns였다. p95는 baseline 10,680/192,924/1,431,986 ns, candidate 5,490/82,723/654,323 ns였다. 이 수치는 JSON 인코딩만 측정하며 실제 세션 전체 성능으로 일반화하지 않는다.

Rust 1.80.1 빌드를 위해 serde 1.0.228과 Wayland protocols 0.32.9 / wlr·plasma 0.3.9를 고정하고 기존 lockfile의 호환되지 않는 전이 의존성을 조정했다. Cargo.toml의 rust-version은 기존 1.75를 유지했다. 1.80.1 빌드는 소유 범위 밖 `src/wayfire.rs:29`에서 `dyn BufRead` → `dyn Read` trait upcasting(E0658)으로 차단된다. 해당 파일 소유자는 `read_frame`을 `R: Read + ?Sized` 제네릭으로 바꾸고 전체 MSRV 검사를 재실행해야 한다. 본 작업에서는 소유 범위 밖 파일을 수정하지 않았다.

CI 인계: `.github/workflows/standalone-rust.yml`에 PR #1354의 release `paired_window_encoding_benchmark -- --ignored --nocapture` job을 추가해야 한다. 이 작업에서는 워크플로를 수정하지 않았다. 실제 Wayland 세션·실기기는 미검증이다.

private D-Bus 명시적 회귀 검사는 별도로 32개 통과했다. 새 `record_output.rs` 자체는 임시 독립 Cargo harness에서 Rust 1.80.1 + `RUSTFLAGS="-D warnings"`로 4개 통과, 벤치마크 1개 ignored, stable Clippy `--all-targets -- -D warnings`도 통과했다. harness와 빌드 산출물 모두 D: 경로를 사용했다. 전체 crate의 stable Clippy는 기존 소스 `window_workspace.rs`, `kwin.rs`, `labwc.rs`, `ext_toplevel.rs`, `wayland_outputs.rs`의 6개 lint로 차단되므로 전체 Clippy 통과를 주장하지 않는다.

## `DEVICE-MUTATION-LEASE-RESERVATION` — Shared device mutation lease reservation

기준 최신 main da4bce187ead90236a5bd12cf4e152bbd63aafb8 (Wave 7 통합 이후 #1602 반영 상태). 이전 수정의 read queue를 유지. beginMutation/beginScopedMutation에서 revision/owner/slot 변경 signal 전에 비통지 mutationGate 예약, 등록 도중 owner forget 또는 token retirement 관측 시 토큰을 반환하지 않고 full refresh. 동기 terminal 재진입을 같은 token에서 중복 거부, 다른 서비스는 한 terminal result를 FIFO로 보존하여 outer cleanup 이후 처리. scope별 비동기 동시 작업은 유지. 실제 CLI/daemon action 재시도 없음. pump가 mutation boundary를 통과하지 않도록 방어. #1557 PowerPolicyState와 별개 shared lease 경계.

실제 QML 함수 V8: 신규 fixture baseline 1 pass/4 fail → candidate 5 pass/0 fail (24 assertions), 기존 #1602 read-queue regression 5 tests/27 assertions pass. Qt Python 2개 추가(미실행). 전체 Qt/Quickshell/실기기 미실행, Draft.

자체 리뷰 후속: non-notifying mutationGate를 public canBeginScopedMutation UI binding predicate에서 제거하고 실제 registerMutation에서 검사한다. 동일 owner의 중첩 terminal이 다른 scope를 이미 제거했을 때 forget의 stale key도 안전하게 건너뛴다. 두 신규 회귀에서 초기 candidate 2 fail → 최종 7/7 tests, 30 assertions; 기존 read queue 5/5 tests, 27 assertions. Qt runtime 여전히 미실행.

## `DEVICE-READ-QUEUE-RESERVATION` — 공유 기기 상태 read queue의 원자적 소비

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. DeviceState.pump는 activeRead를 게시한 후 pending/pendingFull을 각각 지운다. 동기 Qt signal handler가 mutation을 시작하거나 full refresh를 큐에 넣으면 이전 pump가 후속 요청을 지울 수 있다. BridgeProcess.start가 false이면 activeRead도 영구 잔류한다. 두 bool writer를 0/1/2 단일 queue 상태로 교체, non-notifying launch gate, generation/radio snapshot 고정, start 실패의 slot 반환 및 full recovery. 일반 timer/명시적 refresh를 재시도 경로로 유지해 tight loop 없음. 별개 service scoped write 동작 유지. provider loss 후 이미 진행 중이던 full mutation 성공은 새 fallback을 소비하지 않도록 mutationRevision을 비교한다. 기존 정책처럼 정상 full mutation은 queued read를 만족한다.

검증: 실제 QML 함수의 V8 대역 실행, main 1 pass/4 fail -> 후보 5 pass/0 fail, 27 assertions. reader registration 중 mutation, start rejection, glance dequeue 중 full request, provider loss/full completion, 일반 full mutation. 실제 Qt Python regression fixture 2개 추가; PySide6/Quickshell 미설치로 Qt/Node 전체/실기기 미실행. #1557 PowerPolicyState의 lease intent와 별개 DeviceState 경계. Draft.

후속 self-review: read queue만 원자화해도 write registration의 revision/owner/token 신호 중 같은 scope나 exclusive 요청이 중첩될 수 있다. registration gate와 token별 retirement guard 추가. forget은 owner 제거 시 아직 token이 게시되기 전에도 등록을 폐기; token 게시 직후 제거도 0 반환. 독립 scope의 정상 동시 실행은 유지한다. read completion의 중복 호출과 write transition 동안의 stale reset 차단. 추가 V8 회귀 이전 PR 5/9, 개선 9/9, 55 assertions. 실제 Qt fixture 한 개 추가(미실행).

## `DEVICE-SIGNAL-INGRESS` — 장치 관측 이벤트의 불필요한 D-Bus 전달 및 재조회 제거

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 기존 장치 작업자는 시스템 버스의 모든 NameOwnerChanged를 128개 용량 큐에서 수신한 뒤 다섯 이름만 사용한다. 관련 없는 클라이언트 churn도 메시지 전달·역직렬화·select wakeup을 발생시킨다. 다섯 이름을 bus-side arg0 match로 한정하고 병렬 등록한다. 어느 stream 종료도 기존처럼 전체 관측 재연결로 이어진다. 장치 조회/쓰기의 unique owner 확인 및 invalidation은 그대로다. BlueZ는 미페어링 Device1의 명시적인 추가 및 무관한 프로필 interface 추가/제거만 생략한다. Paired 변화, 기존 Device1 제거, adapter/agent/battery, 불명확한 구조는 보수적으로 새 조회한다. 기존 BlueZ 페어링 worker 및 discovery 동작은 변경하지 않는다.

검사:
- 일반 Rust 회귀: `cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml`
- 실제 private dbus-daemon: `cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml private_bus_owner_filter_excludes_unrelated_name_churn -- --ignored --nocapture`
- 같은 private bus에서 기존 broad stream과 신규 exact stream을 함께 등록하여 관련 없는 소유권 128번 획득/해제(256 signals) 전달 수 비교. 목표 broad 256, exact 0; 다섯 이름의 획득/해제 모두 수신 확인. 별개 하드웨어 절전 또는 CPU 실측은 아니다.
- runtime-recovery.yml의 기존 private_bus_ 검사에 자동 포함된다. 로컬 Rust 환경 없음; 작성 시점 미실행.

## `IDLE-INHIBIT-MONOTONIC` — 화면 유휴 억제: 단조 경과시간 계약

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 Date.now() 화면 억제는 벽시계 역행만 보정하며 NTP/수동 시각 전진(예: +1시간)이 15/30/60분 요청을 조기 종료했습니다. 시스템 helper의 실제 lease는 이미 daemon이 소유하지만 UI readout 역시 wall-clock jump로 불일치했습니다.

Quickshell v0.1부터 제공되는 [ElapsedTimer](https://quickshell.org/docs/v0.1.0/types/Quickshell/ElapsedTimer/) (Qt [QElapsedTimer](https://doc.qt.io/qt-6/qelapsedtimer.html)) 사용. 요청 시작/시스템 ack마다 독립 경과시간 원점 reset, 잘못된 역행 sample 무시, 정확한 만료 비교. 별도 타이머/프로세스 추가 없음. 시스템 실제 종료는 여전히 daemon terminal/exit만 결정. Linux monotonic은 suspend를 포함하지 않을 수 있지만 기존 sessionAllowed lifecycle revocation이 suspend 경계를 소유합니다; suspend 감지가 누락된 경우의 보장은 추가하지 않습니다.

V8 production 함수 기반 기존/신규 9 tests, 105 assertions. 기존 Controls 테스트의 경과시간 주입 계약 유지. 실제 Qt fixture와 두 Quickshell stub 모듈 등록, Qt 미실행. 실제 시스템 suspend/Wayland 검증 필요.

## `LOCK-REGISTRY-BYTE-BUDGET` — Wayland lock capability registry byte budget

기준 a71d92b0f9588771014f91f1316386182dcb86b1. MAX_MESSAGES=8192만으로는 최대 길이 65532-byte frame을 수천 번 처리할 수 있다. 읽기 전용 capability probe에 2MiB 누적 frame byte 한도 추가. frame header에서 declared length를 검사해 초과 body를 기다리지 않으며 sync 이후 read-ahead는 계산하지 않는다. recv 한 번 최대 64KiB와 기존 message/time limit 유지. 실제 registry가 2MiB를 넘으면 보수적으로 unavailable로 판정한다. 잠금/인증/절전 실행에는 변경 없음.

로컬 CPython 3.13.5에서 원본/후보 messages/session_lock_advertised 추출본 비교: 2,401,020-byte stream(42 frames)은 기존 True, 후보 byte limit rejection. 64KiB fixture recv 호출 37→32; 실제 Unix socketpair 정상 및 초과 재현, exact limit/read-ahead/split/header-only early rejection 및 message cap 테스트 4/4. 실제 Wayland compositor 미검증. 기존 tests/test_native_lock.py에 추가(기존 runtime-recovery workflow).

재현: python3 -B tests/test_native_lock.py

## `LOCK-ROUTER-DISPATCH-IDENTITY` — LockRouter: exact provider dispatch ownership

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 pendingLock/pendingController/pending 및 clearPending은 별도 동기 signal을 게시하며, 이 사이에 provider 변경/재진입 또는 lockFailed가 발생하면 이전 intent가 새 provider로 전달되거나 다른 요청을 정리할 수 있다. pendingIntent 단일 관측과 비통지 gate, 공급자 변경의 monotonic retirement, native lock 반환 이후 동기 secure/failure 처리, clearPending/notice 이후 actual bridge start 직전 동일 provider/secure 재검증을 적용. 기존 bridge의 session suspend-locked 재검증 및 swaylock 기본 정책 유지. #1566 AutoLockState와 별개. 잠금 해제 경로 변경 없음.

실제 QML 함수 V8: base 3 pass/4 fail, candidate 7 pass/0 fail, 31 assertions. Qt fixture 1개 추가. Qt/실제 logind/Wayland 미실행, Draft. 사용자/외부 provider 코드의 동기 callback은 gate를 통해 처리하며, 별도 프로세스에서 lock loss는 기존 bridge가 재검증한다.

## `LOCK-UNLOCK-GENERATION` — Lock authentication: final unlock generation

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. PAM success 또는 logind Unlock handler는 closeAttempt/finishAttempt 동안 여러 QML property signal 및 pam.abort를 실행한 뒤 sessionLock.locked=false를 쓴다. 동일 lock 객체가 그 사이에 재잠금되거나 sessionLock이 교체되면 기존 성공이 신규 lock으로 전달될 수 있다. lock identity + non-notifying generation을 성공 관측 시 고정, 최종 UI 정리 이후 및 unlockRequested 게시 이후 정확한 owner/generation을 재검증. 새 lock은 새 승인 필요. unlock dispatch gate로 nested finalizer 차단. 기존 PAM result policy, compositor secure 관측, retry cooldown, password clearing, logind request path 및 swaylock fallback은 유지. 별개 #1615는 LockRouter provider dispatch; 이 PR은 LockScreenController의 최종 unlock 경계. 두 PR이 동일 Qt test 파일의 다른 위치를 수정하므로 통합 시 검사 필요.

실제 QML 함수와 실제 StandaloneLogic V8 대역: base 2 pass/4 fail → candidate 6 pass/0 fail, 14 assertions. Qt test 1개 추가(미실행). PAM completion signal에 별도 per-conversation ID가 없으므로 이번 PR은 완료 관측 이후 synchronous generation 경계 보호에 한정하며 native PAM module의 late callback 전반을 해결했다고 주장하지 않는다. Rust/Qt/Wayland/PAM 실기기 미실행, Draft.

## `POWER-POLICY-ACQUISITION-INTENT` — 전원 정책: 전환과 공유 mutation lease의 원자성

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. PowerPolicyState.observe는 전원 전환을 먼저 소비하고 beginMutation을 호출합니다. QML property 변경은 동기 신호를 발생시킬 수 있어 이 호출 중 AC 재연결, 정책 비활성화, 수동 프로필/지원 목록 변경이 가능합니다. 기존 epoch 및 eligible 재검사는 동일 epoch에서의 반전/수동 설정 변경을 놓칩니다. 이미 같은 프로필로 변경되었거나 지원 목록에서 사라진 target도 전송할 수 있었습니다.

구체적인 전환 intent(모니터·device·epoch·plugged·기존 profile·target)를 acquisition 동안 보존하고 동기 입력 변경에서 영구 폐기. 공유 lease 자체의 busy 변경은 무효화 이유가 아니지만 별도 monitor action busy는 최종 확인합니다. 취소 시 정확히 획득한 lease만 null로 해제, 자동 replay 없음. 기존 완료 token·owner 계약 유지. [Qt property binding](https://doc.qt.io/qt-6/qtqml-syntax-propertybinding.html) 및 기존 #1553의 명령 소유권과 별도 전원 정책 경계.

V8에서 실제 QML 함수 추출 및 기존/신규 테스트 콜백 4개, 50 assertions 통과. 실제 Qt Quick regression 추가(미실행), 실제 Node runner 및 전원 프로필 서비스는 아직 미실행.

추가 자체 검토: 실제 non-notifying object gate를 baseline publication 이전부터 sendRadio 직전까지 유지하며, lease/message 신호에서도 재검사. baseline/message reentry 회귀 추가. V8 콜백 5개, 61 assertions 통과.

## `PROCESS-COLD-GPU-OVERLAP` — 시스템 모니터 선택 GPU 계측의 초기 스캔 직렬화 제거

기준 main 8c1df618aee53ad01af8330087ff28e29db6db86. 기존 ProcessResourceSampler는 stale/cold baseline의 첫 CPU/process scan 이후에 GPU worker를 실행했다. 첫 스캔 동안 독립적인 NVIDIA/Intel 읽기가 대기한다. 새 경로는 explicit GPU에서만 동일 worker 한 개를 앞당겨 시작하고 CPU baseline을 기존 소유 thread에 유지한다. CPU 두 scan 및 350ms 구간, warm reuse, 실패 시 baseline 폐기, GPU worker join, 결과 데이터 스키마를 유지한다. 기본 refresh에는 worker를 만들지 않는다. 초기 CPU 실패 시에도 이미 시작한 GPU가 끝날 때까지 join한다. GPU와 CPU의 관측은 원래도 동시에 수집하는 별개 관측이며 이 변경으로 동시 물리 샘플임을 주장하지 않는다.

#### 검증
Linux 컨테이너에서 실제 ProcessResourceSampler class 추출본을 실행했다. 기존 3 tests 중 2개 실패(GPU 시작 순서, 첫 CPU 실패 시 GPU 수명); 후보 3개 통과. 실제 thread/시간과 제어된 I/O delay를 사용한 5쌍 교대 측정, p50 ms:
- scan 50ms, GPU 650ms: 700.87→650.58.
- scan 150ms, GPU 800ms: 950.80→800.51.
- scan 250ms, GPU 900ms: 1150.84→900.57.
동일 GPU 결과 확인. 이는 스케줄링 모델의 실제 실행 시간이며 물리 GPU/DRM ioctl, 실제 /proc scan, Qt UI/전력 수치가 아니다.

```sh
python3 -B -m unittest apps.native.tests.test_process_resources
python3 -B apps/native/tests/benchmark_process_cold_gpu.py --baseline /path/to/main --candidate /path/to/candidate
```
실기기 GPU/Qt와 전체 CI 미검증. 기존 #1297은 선택 프로세스 DRM/NVIDIA 실패 격리, #1234는 host future delivery이며 이 PR은 resource sampler의 독립 worker 시작 시점 개선.

## `PROCESS-CPU-READ-BOUNDARY` — CPU aggregate observation elapsed boundary

기준 a71d92b0f9588771014f91f1316386182dcb86b1. aggregate/per-core CPU는 두 /proc/stat read 시작 시점만 비교해 마지막 read가 suspend/stall을 포함하면 정상 수치로 게시할 수 있고, clock regression이 warm baseline에 남을 수 있었다. 각 read 완료 BOOTTIME 확인 및 first start~last end 5초 예산 적용. 무효 CPU baseline은 empty로 저장하고, 코어 이름, fresh process identities, memory/GPU 및 기존 process baseline reuse를 유지한다. 추가 clock read만 발생, /proc read 수 또는 sleep 증가 없음. 커널 I/O 자체를 중단하거나 physical suspend를 검증한 것은 아니다.

CPython 3.13.5: 원본/후보 ProcessResourceSampler 전체 클래스 FNV bee05186/4ddcec19. 모의 elapsed clock 5/5 비교 테스트 통과. 마지막 6초 stall, 두 읽기 합계 5초 초과, 첫/마지막 clock regression에서 원본 50% 표시→후보 unknown. 마지막 regression 이후 warm CPU 1회 더 unknown, 다음 정상 표본 50% 복구, process warm scan count 유지. 정상 cold/warm 출력 동등. process combiner 및 GPU/memory provider fixture 사용. CI 기존 test_process_resources.py에 실제 observation fixture를 사용하는 신규 5 tests 추가, 전체 checkout/실제 절전 미검증.

## `PROCESS-FIXTURE-PID-20261210` — Process fixture PID 계약 복구

기준 `cd6e95371edb592c25500a3e45a91b89a428ec21`. [Runtime recovery](https://github.com/choru06/Marshmallow/actions/runs/48476645319/job/148913729788)의 pre-PID test는 kills=[9]를 관찰했다. Python QObject.setProperty로 0을 기록해도 QML running-dependent binding은 유지되며, running 변경으로 1234가 다시 계산된다. [Qt 공식 문서](https://doc.qt.io/qt-6.10/qtqml-cppintegration-interactqmlfromcpp.html)에서 QObject::setProperty와 QQmlProperty::write의 binding 제거 차이 확인. 외부 코드 차용 없음.

[Native package checks](https://github.com/choru06/Marshmallow/actions/runs/48476645208/job/148913729808)의 세 idle-inhibit test 실패는 prepare_imports가 공통 Process fixture 위에 settings-stubs Process를 덮어쓰는데 그 파일에는 processId 자체가 없다는 사실과 일치한다. 실제 helper의 양수 PID signal 경로를 테스트가 모델링하지 못하고 pre-PID 취소 경로로 들어간다.

두 fixture의 PID 계약을 일치시키고 시작 전 PID 상태를 명시적인 fixture 입력으로 분리한다. bridge test는 null/0을 시작 이후 직접 확인하고 signal 금지, timeout 결과와 양수 PID 재시작을 확인한다. controls test는 pre-PID 취소 뒤 양수 PID의 정상 SIGTERM 경로까지 검증한다. 배포 QML과 kill 보호 조건은 변경하지 않는다.

검증: 실제 `tests/test_bridge_lifecycle.js` 본문과 BridgeProcess.qml 메서드를 V8 Function, Node test/assert 대역으로 실행해 6/6, 65 assertions 통과. 이는 실제 Qt signal/binding 테스트가 아니다. PySide6/qmltestrunner 부재와 clone DNS 실패로 추가 Qt 검증은 CI에 위임한다. 다른 QML 실패는 이 PR의 범위가 아니다.

## `PROCESS-QUERY-PARTITION` — 프로세스 검색의 구조화된 후보 작업 절감

기준 8c1df618aee53ad01af8330087ff28e29db6db86. 기존 일반 검색은 모든 PID를 문자열로 변환하고 상태 불일치 행도 그 비용을 지불했다. ASCII decimal만 canonical PID와 일치할 수 있으므로 query-only 분리, state 선필터, 단일 이름 term 빠른 경로, 혼합 검색의 이름 우선 및 지연 PID 변환을 적용. 숫자 단독 검색은 기존 PID-first shortcut 보존. 정렬 및 identity 계약 변경 없음.

Linux 컨테이너에서 원본/후보 search_text~filter_processes 구간 실제 코드를 실행 (FNV-1a UTF-16: 7702f437 / 234ac8fa). 4096행, 250개 결정적 혼합 query 및 추가 고정 query 결과 동일. PID conversion 회귀 기준 4 subcase 각각 4096회(실패), 후보 각각 0회(통과). 후보 3 tests 통과. 실제 Python 함수 A/B 교대 60쌍 p50/p95 ms (한 그룹 전체):
- 이름/상태 4 query: 4.138/5.406 → 2.295/3.469
- 혼합 3 query: 3.285/4.100 → 2.275/2.793
- 숫자 3 query: 3.170/4.435 → 2.882/4.426
합성 데이터이며 Qt end-to-end, /proc I/O, 전력 수치 아님. 로컬 extraction은 reference로 기준 함수를 사용했고 저장소 테스트는 독립적인 단순 reference 구현을 포함한다. 전체 모듈/CI 미실행.

```sh
python3 -B -m unittest apps.native.tests.test_process_query_partition
git show 8c1df618aee53ad01af8330087ff28e29db6db86:apps/native/processes.py >/tmp/mm-process-base.py
python3 -B apps/native/tests/benchmark_process_query_partition.py --baseline /tmp/mm-process-base.py --candidate apps/native/processes.py
```
#1300은 tree sort budget, #1310은 /proc observation; 별도 search 변경.

## `PROCESS-REFRESH-START` — 프로세스 갱신 시작 실패와 관측 소유권

- 기준: main `e60c94c1b8360dc230b7b76b3038a2bd58fc63e9`.
- 원인: Python ThreadPoolExecutor.submit은 큐에 작업을 넣은 뒤 스레드를 시작한다. 시작 실패 시 예외가 UI 슬롯으로 유출되고, 이전 관측의 PID/토큰이 유지되며, 이후 제출에서 거절된 작업이 실행될 수 있다.
- 실패한 executor의 미실행 작업을 취소하고 폐기한다. 기본 CPU/IO 샘플러의 기준점을 초기화하며 기존 worker-side 실패 경로로 빈 snapshot, 실패 상태, history gap 및 새 generation을 함께 공개한다. 사용자 정의 reader는 교체하지 않는다.
- 완료 전달 등록은 busyChanged 이전에 완료한다. GPU 요청은 실제 제출 성공 여부를 반환한다. 새 동작은 기존 프로세스 종료 권한을 확대하지 않는다.
- 중복 조사: #1850은 보조 GPU worker 시작 실패, 이 변경은 ProcessHost의 최상위 관측 lane.
- 외부 코드 도입 및 의존성 변경 없음. MIT 셸만 변경.
- 검증: Python 3.13 실제 ThreadPoolExecutor와 Thread.start 실패 주입. 원본 메서드 구간 FNV-1a 0xb09d08fb (2312 UTF-16 code units), 수정 0xc7692a5c (3288). 로컬 구간 harness에서 실제 실행기, 신호/전달 및 샘플러 대역 사용. RED 2 errors/1 failure/1 pass, GREEN 4/4 pass. 실패 generation 폐기, 재시도 큐, 기준점 초기화, busy 등록 순서 및 일반 reader 실패 보존 확인.
- 실제 ProcessHost/Qt regression 4개 추가, native-apps.yml 등록. 로컬 PySide6 미설치 및 GitHub DNS 제한 때문에 전체 Qt/CI 미실행. Draft로 검토 요청.

## `PROCESS-TREE-BUDGET` — 확장 프로세스 트리의 표시 예산 기반 정렬

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 기존에는 접힌 큰 트리에서만 lazy sibling ranking을 사용했다. 기본 확장 상태에서도 최대 512행만 보이므로 방문하지 않는 가지의 정렬 키 계산과 전체 정렬은 필요 없다. 검색의 전역 순위와 작은 트리 경로는 그대로. 모든 부모 식별자, 중복 PID, cycle 및 uid/start tick 검증은 유지. 기존 sibling ordering/표시 예산 코드를 재사용한다.

#### 로컬 검증
Linux CPython, 기준 process_tree.py Git blob `6ccb29fee6de13917c3a6b579990f57c5688db21` 일치, 후보 blob `72e5aac61a9fb6bfe6a65af3f96711dec6fa1b82` 일치 예정. 실제 processes.py의 검색/정렬 원문 FNV-1a a9458aac. 전체 clone DNS 제한 때문에 해당 순수 코드 격리 비교.
- 4096개 깊은 chain, 기본 512행, name 정규화 호출 4097→0, 결과 일치. (이전 4096개의 이름 + 빈 검색어 1회.)
- seed 20261209의 무작위 200 트리 × 4 정렬 × 6 검색 = 4800 비교 일치. 중복 PID, 임의 부모, 누락/UID/시작 tick, cycle, 제한 및 접기 포함.
- 4096행 합성 구조, 15회 교차(1회 warmup) median ms. 결과 일치. 아래는 name 순서; 다른 정렬도 비교.
| 구조 | 기준 | 후보 |
|---|---:|---:|
| flat | 8.178 | 7.740 |
| star | 11.595 | 10.901 |
| deep | 10.672 | 5.271 |
| balanced | 10.466 | 6.496 |
| groups | 11.065 | 6.409 |
| mixed | 11.944 | 6.747 |

pid 순 flat 4.172→4.221ms로 이점 없음(약 1.2% 차이). 전수 비교는 CPU 함수 비용이며 /proc I/O, Qt 프레임, 실제 시스템의 트리 분포가 아니다. 새로운 test_process_tree.py 회귀는 기존 Native apps CI에 포함. 재현: `python -B apps/native/tests/benchmark_process_tree_budget.py --baseline /path/to/base --candidate /path/to/candidate --shape deep --order name`.

## `RECORDING-PINNED-PUBLICATION` — Native recording: descriptor-bound publication

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 Stage::verify/same_inode는 열린 inode를 확인하나 Stage::publish의 fs::hard_link는 source/destination pathname을 다시 해석한다. Linux [linkat(2)](https://www.man7.org/linux/man-pages/man2/linkat.2.html)와 [rustix linkat](https://docs.rs/rustix/1.1.4/rustix/fs/fn.linkat.html)의 descriptor 기반 계약을 이용한다. 부모 directory를 open하고 stage create/stat/cleanup/destination link 모두 해당 fd 기준으로 처리. 검증된 file fd의 procfs 경로를 SYMLINK_FOLLOW로 linkat 하므로 새 이름이 다른 inode를 가리켜도 그 inode가 게시되지 않는다. 이름 충돌은 원자적으로 실패. 부모 경로 변경은 verify/preflight/postflight에서 확인, 잘못된 성공 경로를 보고하지 않는다. 기존 0600, consent, session lock, encoder cancellation, file format 및 size 제한 유지. Linux procfs가 필요하며 현재 녹화 encoder도 /proc/self/fd/1 사용. 외부 의존성 추가 없음.

한계: 같은 UID가 파일의 내용을 직접 수정하는 경우나 검증과 unlinkat 사이의 임시 이름 교체까지 완전히 방어하는 보안 경계는 아니다. 부모 rename이 마지막 link와 postflight 사이에 발생하면 원래 디렉터리에 검증된 파일이 남을 수 있지만 새 디렉터리로 리디렉션되지 않으며 성공 경로를 반환하지 않는다. 모호한 파일을 사후 삭제하지 않는다. 일반 성공 경로는 이전과 동일.

검증: 실제 Linux libc linkat syscall 실험(컨테이너 Python ctypes)에서 열린 inode 정확한 게시, EEXIST 비덮어쓰기, 교체 임시 파일 보존, 부모 rename 후 원래 fd directory에만 게시 4개 확인. Rust 실제 Stage의 source replacement 및 parent replacement 회귀 2개 추가; 기존 collision/format 테스트 유지. cargo/rustc/실제 녹화/Wayland 미실행 Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml stage_
cargo test --locked --manifest-path compositor/Cargo.toml
```

## `RECORDING-RESULT-DISPATCH` — 녹화 결과의 검사·재생 명령 소유권

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. RecordingState.runResult는 target/kind/ticket을 따로 게시한 뒤 helper를 실행. 게시 중 allowed=false→true 또는 이력 row 제거→재등장, 동기 녹화 시작/다른 결과 실행이 발생하면 취소된 경로나 새로운 작업과 겹친 명령을 실행할 수 있습니다. 기존 완료 시점의 epoch/identity 검사만으로는 dispatch 자체를 막지 못합니다.

결과 작업의 non-notifying owner를 최초 게시 전 확보, allowed 및 정확한 row identity retirement를 영구 보존하고 실행 직전 재검사. 기존 녹화 시작과 상호 배제, 완료 중 cleanup 및 nested dispatch 차단. 기존 validation, BridgeProcess의 stdout/exit 계약과 파일 경로 검사 유지. 이미 시작된 외부 플레이어를 강제로 종료하지 않으며, helper의 실행 후 외부 작업 취소를 보장하지 않습니다. #1711 캡처 예약과 별도 경계.

V8 기존 녹화 시작 및 신규 결과 작업 생산 함수 9 tests/151 assertions 통과. 실제 Qt signal 회귀 2개 추가(미실행). 실제 player/lock session 미검증.

추가 검토: metadata publication 자체에서 row loss→return이 발생하거나 완료 뒤 record가 제거되면 resultInfo가 부활하지 않도록 clear. V8 기존/신규 10 tests/156 assertions 통과.

## `RECORDING-RESULT-PREOPEN-INODE` — Recording result: regular inode before I/O

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 validated는 O_NONBLOCK|O_NOFOLLOW로 열고 fstat하여 유형을 확인한다. O_NONBLOCK는 device open side effect 방지 계약이 아니다. Linux O_PATH|O_NOFOLLOW로 먼저 inode metadata를 pin하고 regular/private/single-link/size 검증 이후 procfs fd를 읽기용으로 reopen한다. 파일 경로 및 부모 directory가 처음 관측과 일치하는지 magic read 직전/직후, probe/play 전후 기존 계약에 맞게 확인. signature에 uid/nlink도 추가. #1600은 Rust compositor publication, 이번 PR은 Python 결과 읽기/검증으로 별개. 기존 xdg-open의 경로 기반 player reopen 한계는 유지하며 pinned external playback이라고 주장하지 않는다.

실제 Linux Python 실행: 원본 source/test Git blob f691556cedfd8963b7d3869d332dd0fe6e4649ff / 6470e00ba29097c2d7beac8ab8080975ac067a58 일치. 동일 regression suite baseline 4 failures (FIFO/directory/symlink subtests 및 pin/reopen replacement), candidate 11/11 pass 0.506s. 실제 ffmpeg/ffprobe WebM 생성·duration 테스트 포함. 검증 환경은 portal_record.recording_folder import stub(모든 test가 allowed_folders를 patch), full repo/portal runtime 미실행. 검증 candidate blob d589d6ff0ece8d69d424f53c6aefde08589b8abe / 74c530e9ccd0eed611fbc4716b8e9901a064278f. 외부 의존성 없음. Draft.

## `RECOVERY-SNAPSHOT-VIEW-LIFETIME` — Recovery snapshot view lifetime

Baseline main a71d92b0f9588771014f91f1316386182dcb86b1. Runtime recovery job 147993008590 in #1403 completed the preceding tests but reported `Connections ... onSnapshotChanged ... no signal of the target matches the name` in RecoverySnapshots.qml and then `chooser.count 0 != 1` in test_snapshot_chooser_label_tracks_selection_and_refresh. Earlier runs also reported exit 139. No native stack for the earlier crash; do not treat it as proven to have the same cause.

- Cache the lazy-created QObject subclass for the process lifetime instead of generating a new Qt metaobject with the same class name for each controller. Keep Qt imports lazy.
- Separate catalog notifications from selection/preview notifications. The QML ComboBox consumes a typed QStringList; controller remains sole owner of snapshot IDs, eligibility and approval token. A selection/checkbox/preview update no longer replaces the catalog model. Closing the catalog or changing the list closes the old popup; collapsing retires explicit checkbox approval and disables restore until reopened and checked again.
- Test teardown destroys the engine synchronously before releasing its Python controller; worker shutdown precedes destruction. Do not assume a timed event loop wait processes deferred deletes.
- Tests cover repeated type identity, separate list signal, explicit approval on reopen, existing selection/preview/restore. No diagnostic warning suppression, no forced test skip, no settings mutation outside fixtures.

References: Qt 6.12 ComboBox single-role models (https://doc.qt.io/qt-6/qml-qtquick-controls-combobox.html), QQmlApplicationEngine root ownership (https://doc.qt.io/qt-6/qqmlapplicationengine.html). Actual Qt CI pending; no claim that prior intermittent segmentation fault is solved.

Self-review: guard early QML initialization of the popup and reject an invalid catalog atomically (empty list + invalidated selection), rather than publishing partially parsed rows. Regression checks that an invalid refresh leaves no row or approval. No runtime result claimed before CI.

## `REMOTE-LAUNCH-RESERVATION` — 원격 데스크톱 시작 취소와 payload 소유권

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. RemoteState.connect는 phase와 여러 공개 필드를 먼저 게시하고 실제 Process.running을 나중에 설정한다. 동기 phaseChanged/environmentChanged에서 disconnect를 호출하면 이전 launch가 그대로 진행할 수 있다. 또한 profile getter가 재진입하거나 표시 identity와 실제 payload를 다르게 만들 수 있다. non-notifying launch reservation, 단일 JSON snapshot, dispatch 직전 monotonic cancellation 확인, 미전송 payload 정리, timer 선행 arm으로 수정한다. 실제 dispatch 이후에는 기존 SIGTERM/terminal evidence 계약 유지. 비밀번호는 기존처럼 환경으로만 전달, 로그/새 파일 없음.

실제 QML 함수 V8 대역 테스트 main 1 pass/3 fail -> 후보 4 pass/0 fail, 28 assertions. phase/environment 동기 취소, getter 재진입 및 단일 identity, circular payload, 정상 dispatch. Qt fixture 1개 추가(미실행). 실제 FreeRDP/Qt 세션 미실행. Draft.

## `REMOTE-PROBE-PUBLICATION` — RDP 프로필 탐색 완료와 변경 결과의 소유권

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 기존 RemoteState.finishProbe는 loading=false를 먼저 게시. 동기 loadingChanged refresh가 새 probe의 superseded=false를 설정하면, 이미 관리 결과로 폐기된 이전 probe가 삭제된 프로필을 재게시. 정상 완료도 loading=false 시점의 UI가 이전 snapshot을 읽습니다. refresh의 loading=true 이전에 superseded 초기화가 이뤄지지 않아 해당 게시 중의 관리 완료 증거도 덮어쓸 수 있습니다.

non-notifying gate로 probe 시작 및 완료 경계를 예약하고, 이전 superseded 증거를 유지한 채 snapshot/error를 게시한 후 loading을 해제. 기존 probe/management 병렬 실행, helper command, 저장/삭제 및 오류 의미는 그대로입니다. 자동 재시도/새 프로세스 추가 없음. 동기 재진입 refresh는 거절하며 이후 명시적 refresh는 정상 동작.

V8 production function tests: main 1 pass/3 fail, candidate 4 pass/26 assertions. Qt signal 연결 회귀 추가(미실행). 실제 FreeRDP/keyring/Qt 미검증.

## `VOLUME-DEFAULT-LIFETIME` — 기본 오디오 장치 생명주기 확인

#### 문제와 설계
기존 VolumeState는 default QObject가 남아 있으면 provider/graph가 사라져도 ready 상태로 쓰기를 허용했다. 확인 시점의 객체 일치만 검사하므로 A-B-A 전환 또는 재연결 이후 오래된 요청을 성공으로 오인할 수 있다. 기본 장치의 ready를 provider와 live graph에 결합하고, 각 방향의 default/ready/선택 시작 이벤트에서 세대를 갱신한다. setter 호출 전 세대를 캡처해 동기 reentrancy에서도 새 세대를 빌리지 못하게 한다. 입력/출력 독립성, virtual device 포함 기존 graph 필터, 관측된 필드만 확인하는 동작을 보존한다.

#### 검증
실제 production 함수 및 binding 표현식 기반 V8 회귀: main 0 pass/3 fail, 변경 3 pass/0 fail, 12 assertions. QML 신호는 모형이며 실제 Qt 회귀도 추가했다. Qt/PipeWire 실환경 실행은 아직 불가. 전체 CI 및 장치 hotplug 검증 필요.

## `WIFI-JOIN-CLEANUP-IDENTITY` — Wi-Fi 실패 정리의 시도 UUID 경계

#1322의 제한 병렬 조회를 유지하면서 같은 파일의 별도 안전성 결함을 수정한다. 기존 lost-reply cleanup은 요청 전 관측된 경로를 제외한 모든 같은 SSID/name profile을 삭제할 수 있었다. 외부 클라이언트가 AddAndActivateConnection과 경쟁해 같은 네트워크의 다른 profile을 생성하면 소유권 근거가 아니다.

- Linux /dev/urandom에서 16bytes를 읽어 RFC4122 v4 UUID 생성, AddAndActivateConnection의 connection.uuid로 명시. 새 dependency 없음. 실패 시 mutation 전 종료.
- returned path 또는 lost-reply에서 새 경로만 bounded 조회하여 exact UUID 확인. 기존 known path 제외, ambiguous/failed read 거부. 삭제 직전 GetSettings에서 UUID/type/name/SSID 모두 일치해야 단 한 번 Delete. 기존 owner 고정, deadline, secret, activation 및 cleanup reserve 유지.
- timeout/transport 불확실 응답 후 UUID가 보이지 않으면 cleanup-failed (뒤늦은 생성 가능), 명시적 거부 + 부재는 rejected. 알려지지 않은 결과를 삭제 성공으로 주장하지 않는다.
- 여전히 NetworkManager Delete 자체는 atomic compare-and-delete API가 아니며 최종 읽기와 쓰기 사이 서비스 측 경쟁은 남는다. timeout 후 뒤늦은 생성을 강제로 취소하지 않는다. 다른 profile UUID를 추측해 삭제하지 않는다.
- private bus fixture: same-name foreign profile created after preflight during refusal/lost reply/wrong returned path/timeout; foreign profile must survive, own UUID alone deleted when found. 256 UUID format/uniqueness regression. Rust toolchain 미설치로 compile/fixture execution CI 대기.
- API: https://networkmanager.dev/docs/api/latest/settings-connection.html ; https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.Settings.Connection.html

## `WIFI-JOIN-PREFLIGHT` — 보안 Wi-Fi 연결 준비의 bounded concurrent D-Bus 조회

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. Wi-Fi 연결의 fresh AP 식별과 saved-profile 확인은 각각 최대 512개를 한 번씩 직렬 조회한다. 밀집 무선 환경/저속 버스에서는 준비 단계가 전체 45초 기한과 정리 예산을 소비한다. 기존 network/saved_wifi_path와 같은 ordered buffered(8)를 AP와 profile 관측에 적용한다. 장치별로 순차 처리하고 한 번에 최대 8개 관측, provider 순서 유지. BSSID→SSID→보안 검사, 사라진 AP skip, 중복 대상 거부, 프로필 전체 조회 실패 시 fail closed, profile cap 및 기존 AP/device 관측 한도 유지. 기존 secret 처리, owner 고정, deadline, 활성화/삭제 쓰기 직렬 및 rollback 계약 변경 없음. 각 read-only future는 mutation을 하지 않는다.

private dbus-daemon fixture에서 동일 production helper의 limit=1 vs 8을 실제 29 AP/25 saved profile read(12ms delay per observed property/method)로 3회 교차 측정하고 워밍업 1회. 동일 결과/실제 읽기 수/동시성 상한/duplicate AP/누락 profile 및 무변경 검증. 시간 raw sample 출력, CI 실행 전 수치 단정하지 않음. 기존 private_bus_ CI 집합에 자동 포함. `cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml private_bus_wifi_join_bounded_parallel_target_and_profile_reads -- --ignored --nocapture`. 로컬 Rust 부재; 실제 NetworkManager 및 하드웨어 미검증.
