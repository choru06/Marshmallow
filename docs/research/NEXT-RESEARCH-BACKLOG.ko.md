# 다음 기술 연구 백로그 — 공개 소스 우선, 실험 증거 기반

2026-12-04 · [상위 전략](../OS-TECHNOLOGY-STRATEGY.ko.md) · [연구 목록](README.ko.md)

현재까지 목차의 72개 후속 연구는 공개 자료와 기존 소스, 제한된 산술/합성/로컬 fixture를 비교했다. 본 문서는 다음 연구 후보와 착수/중단 기준이며, 아래 진행 기록으로 완료 수준을 구분한다. 실제 구현·벤치마크를 완료했다고 표시하지 않는다.

## 1. 다음 연구 순위 — REA 없이 진행 가능

| 우선 | 연구 / 참고 대상 | 구체적 결과물 | 필요한 환경 및 완료 기준 |
| --- | --- | --- | --- |
| P0 | **PR 통합 및 회귀** — #9~#16 최신 head, QML/Rust/Python CI | 공통 파일 충돌/중복 상태 machine 및 테스트 fixture 목록, 통합 후보별 계약 | Git merge/diff, CI, 실제 Wayland smoke. 기존 조사 head를 최신으로 갱신; 문서만으로 merge 안전성을 주장하지 않음 |
| P0 | **Agent broker 실제 프로토타입** — #15/#16, D-Bus/AF_UNIX, XDG Portal, AT-SPI | 동일 UID라도 app/session scope가 격리된 계산기 preview transport, revoke/expiry/oversize fixture | Linux 격리 테스트, 앱/host 통합. 임의 tool·파일·입력 권한 없음 |
| P0 | **파일 작업 실패 안전성** — GIO/KIO/QSaveFile/SQLite | copy/move/trash/restore의 공통 transaction, crash injection harness | 임시 파일시스템과 fault injection, 원본 보존, undo 제한. 실제 사용자 파일 사용 금지 |
| P1 | **Compositor 기능별 비교** — KWin, Niri, Wayfire, Hyprland, Labwc | API 지원/버전/license/프로토콜/실패 복구 matrix, 주력 후보 선택 근거 | 동일 실제 GPU/IME/태블릿 장비. #14 기존 평가표 사용 |
| P1 | **공통 SceneGraph 렌더링** — Qt Quick, Mutter Clutter, KWin effect, AOSP transitions | UI/render thread 분리, animation retarget/coalescing, 실제 frame timeline, zero-copy 가능 범위 | Qt/Wayland 실제 세션·GPU 및 presentation feedback; synthetic 곡선과 실제 표시 구분 |
| P1 | **한국어 IME·접근성·단축키** — Fcitx5, AT-SPI, Orca, xdg-activation | Unicode/포커스/role/state/keyboard regression, toolkit별 app matrix | 실제 한국어 입력기와 스크린리더, touch/tablet, XWayland |
| P1 | **데스크톱 셸 memory/performance budget** — PSI, systemd user scopes, Quickshell | PSS/CPU/IPC frequency/timer lifetime/24시간 누수 진단과 A/B | read-only 측정 먼저. sched_ext 및 강제 정책 제외 |
| P1 | **MallowKit 앱 toolkit** — Qt Quick Controls, libadwaita, libcosmic | 토큰/상태/semantic role/IME/undo, responsive editor lifecycle 및 public API 버전 계약 | #16의 기존 UI 및 테스트 기반. 새 UI framework를 병렬 개발하지 않음 |
| P1 | **파일 검색과 thumbnail PoC** — KRunner/Baloo, Haiku, SQLite, freedesktop | 합성 데이터 1k/10k/100k, 한글·초성·두벌식, invalidation 및 cache budget | 실행 가능 benchmark 및 보안 fixture. 사용자 홈 전문 인덱스 금지 |
| P1 | **RDP 및 기기 연결 lifecycle** — #9, FreeRDP/KDE Connect | 실제 ready signal, 출력 원복 lease, account scope 및 pairing capability | 고정 버전 source review, Windows/Android/iOS 실제 장치, 가짜 credential |
| P2 | **Live Activities / 아일랜드 producer SDK** — Android notification progress, MPRIS, KDE job tracker | producer role/owner/generation/revision, priority·dismiss·privacy 및 작업 상태 | 음악/타이머/파일 복사/렌더 합성 producer 후 실제 provider |
| P2 | **자동화 및 에이전트 실행 평가** — App Intents, MCP 명세, AT-SPI, XDG | native/semantic/visual 경로의 task success, action count, latency, 오류·재계획, 권한 위반 0 | synthetic workspace와 실제 opt-in sandbox 별도, 외부 계정/데이터 없음 |
| P2 | **3D asset worker·색 관리** — glTF, Blender API, OCIO, ICC, Qt RHI | decoder/asset budget, render event add-on, thumbnail·색 공간 및 경로 검증 | fixture corpus 및 실제 GPU/디스플레이. .blend 자동 실행 금지 |
| P2 | **게임·Windows/Android 앱 호환** — Steam Proton, Wine, Gamescope, Waydroid | native/translated/remote 앱별 기능 및 실패 matrix | 실제 게임·앱·권한·드라이버. anti-cheat/DRM 우회 금지 |
| P2 | **확장 생태계** — Flatpak, KDE Store, GNOME Extensions, TUF | declaration-only theme package, API compatibility, signing/update/revoke | 악성 package fixture 및 trust/rollback 검증, 실행 코드는 별도 sandbox |
| P3 | **OS deployment 비교** — Fedora Atomic, openSUSE transactional, NixOS/Guix | 동일 target에서 이미지 크기/업데이트/롤백/데이터 보존 비교 | VM 및 실제 테스트 기기, 사용자의 host 설치·파티션 변경 금지 |
| P3 | **독립 compositor 필요성** — Smithay/wlroots/KWin | 기존 backend에서 해결 불가한 요구와 유지 비용/보안 trade-off RFC | 주력 compositor 실측 완료 후. 직접 작성이 필수라는 전제 없음 |

## 2. 3차 연구 이후 진행 상태 (2026-12-04)

| 연구 | 이번 확보한 증거 | 남은 우선 작업 |
| --- | --- | --- |
| [PR 통합](INTEGRATION-REFRESH-20261204.ko.md) | 최신 head 및 파일 교집합 재조회 | 실제 통합 후보의 merge/diff/테스트 |
| [AI broker](AI-BROKER-LOCAL-FIXTURE.ko.md) | 별도 프로세스 AF_UNIX와 preview-only 정책 fixture 10/10 | #15/#16 실제 app/host 연결, UI 승인, 강제 격리 |
| [파일 작업](FILE-CRASH-BOUNDARY-FIXTURE.ko.md) | 실제 프로세스 중단 3개 및 no-clobber | 기존 설치/파일 앱에서 장애 주입, VM 전원 장애 |
| [검색](SEARCH-SCALE-BENCHMARK.ko.md) | 1k/10k/100k SQLite 및 prefix index 비용/속도 측정 | persistent DB, 현실적 corpus, ranking·IME·async |
| [프레임](FRAME-SCHEDULING-AND-JANK.ko.md) | KWin 공개 소스와 AOSP/Qt/Wayland, queue 모델 | 실제 Qt/compositor 로그, #11 진단 연동, 물리 출력·입력 지연 |

이 다섯 항목은 문헌/소스 및 일부 독립 fixture 단계까지 진전했으며 통합 및 실기기 단계는 아직 열려 있다. 나머지 연구 후보는 이 문서의 우선순위를 유지한다. 다음 독립 연구 후보는 MallowKit 접근성/IME, 실제 shader/asset parser fixture, Live Activities producer 상태 계약 및 배포 failure harness를 우선한다.

## 2.1. 4차 연구 진행 상태

| 연구 | 추가 증거 | 다음 gate |
| --- | --- | --- |
| [재질·블러](MATERIAL-BLUR-ALPHA-BUDGET.ko.md) | 실제 SciPy CPU direct/separable 비교, premultiplied alpha | 기존 #11 QSB pixel fixture에서 투명 경계·분수 DPR, GPU 및 native blur A/B |
| [접근성](ACCESSIBILITY-SEMANTICS-GRAPHEMES.ko.md) | #16 표준 Control 및 adaptive 구조 확인, 7개 Unicode segmentation | 실제 Qt tree/Orca/IME/focus, semantic broker |
| [아일랜드](ISLAND-ACTIVITY-LIFECYCLE.ko.md) | 12개 producer lifecycle assertion | 기존 Timer/Media/Island adapter 통합, 실제 KDE/Blender producer |
| [3D](GLTF-ACCESSOR-VALIDATION.ko.md) | 실제 GLB CPU decode + 10개 제한 검사 | 참조 validator와 corpus, 외부 URI/worker sandbox, GPU 렌더 |
| [터미널](TERMINAL-PTY-STREAM-LIFECYCLE.ko.md) | 실제 PTY resize/exit 및 incremental UTF-8 | 공개 terminal engine 선택, parser corpus, QML·IME/접근성 |

다음 독립 연구로는 실제 #15/#16 app contract를 사용한 integration fixture, persistent SQLite index의 update/crash/rebuild, 입력 시간축 및 좌표/pen pressure, QML binding/cache lifetime, 테마 패키지/서명과 path traversal, compositor API 비교 및 libcosmic/libadwaita responsive toolkit을 추천한다. 실제 Qt/Wayland 환경이 없는 상태에서는 물리 화면·GPU·Orca·pen 성능의 결과를 만들어 내지 않는다.

## 2.2. 5차 연구 진행 상태

| 연구 | 추가 증거 | 다음 gate |
| --- | --- | --- |
| [FTS5 일관성](FTS-PERSISTENCE-CONSISTENCY.ko.md) | 실제 persistent WAL/reader snapshot/rollback/child 종료/rebuild | watcher reconcile, 실제 provider 및 disk/동시성 측정 |
| [테마 ZIP](THEME-ARCHIVE-PREFLIGHT.ko.md) | 실제 12개 ZIP 사전 판정 | bounded extractor, asset parser, TUF trust 및 원복 |
| [Native Intent](NATIVE-INTENT-SOURCE-VERIFICATION.ko.md) | #16 실제 두 원본 파일 blob hash 확인 후 19/19 시험 | #15와 실제 app IPC, 승인 UI/권한 격리 |
| [펜 입력](PEN-INPUT-PREDICTION.ko.md) | prediction/pressure/rotation 모델, 급반전 worst-case 확인 | 실제 pen/Qt/libinput, visual-only A/B, compositor presentation |
| [텍스처 캐시](TEXTURE-CACHE-RESOURCE-LIFETIME.ko.md) | 실제 PNG decoded bytes, 2/4MiB LRU 모델 | Qt/QSG renderer 수명, 실제 GPU/RSS/PSS, 24시간 시험 |

다음 독립 연구 우선순위: (1) #15 실제 strict protocol parser와 기존 theme approval/undo 검증 및 #16 transport adapter RFC, (2) 실제 #16 NotesStore 동시 편집·revision 충돌/복구 테스트, (3) MallowKit 실제 theme token/대비 및 adaptive layout 계약과 libadwaita/libcosmic 비교, (4) Compositor capability/API source matrix (KWin/Niri/Hyprland/Wayfire/Labwc) 및 #14 최신 변경 반영, (5) Linux inotify overflow/rename/watch lifetime와 파일 검색 동기화, (6) ICC/OCIO 색 변환의 독립 fixture, (7) systemd 서비스 장애 복구 및 Linux PSS 계측 fixture. 물리 GPU·태블릿·Wayland/Orca는 실제 환경이 필요한 별도 gate로 유지한다.

## 2.3. 6차 연구 진행 상태

| 연구 | 추가 증거 | 다음 gate |
| --- | --- | --- |
| [실제 NotesStore](NOTES-STORE-SOURCE-VERIFICATION.ko.md) | #16 원본 Git blob 일치, 두 SQLite 연결 18/18, lock/busy/재개 | notes_host/QML 미저장 초안, 실제 backup/restore |
| [실제 AI 프로토콜](AI-PROTOCOL-SOURCE-VERIFICATION.ko.md) | #15 원본 3개 Git blob 일치, 22/22 offline 프레임/승인/Undo | #15/#16 실제 app IPC 및 host-only UI 승인 |
| [inotify](INOTIFY-INDEX-RECONCILIATION.ko.md) | 실제 rename, watch inode 수명 및 큐 16384 초과 | persistent FTS와 scope-aware reconcile 통합 |
| [컴포지터 매트릭스](COMPOSITOR-CAPABILITY-SOURCE-MATRIX.ko.md) | #14 최신 26b9c16 Rust 6개 모듈 정적 비교 | 실제 Rust build/test 및 동일 장치 5종 비교 |
| [ICC](COLOR-PIPELINE-ICC-FIXTURE.ko.md) | 실제 Pillow/LittleCMS 8색 왕복 및 PNG profile 보존 | 고정밀도/OCIO/Qt/실제 물리 HDR 출력 |

다음 독립 연구는 (1) #15/#16의 실제 원본 모듈을 함께 로드한 typed host adapter 프로토타입 및 격리된 통합 fixture, (2) MallowKit의 실제 theme_snapshot와 SettingsSchema의 역할/버전 대응 및 libadwaita/libcosmic adaptive layout 비교, (3) Landlock의 실제 ABI·권한 제한 및 시스템 서비스 장애 복구/child supervision, (4) Linux PSS/메모리 수명 측정 및 QML binding/캐시 계측, (5) inotify→SQLite의 end-to-end 합성 인덱스 복구, (6) 안전한 선언형 테마 staging/원자적 publish 및 TUF 라이브러리, (7) D-Bus/Portal의 소유자·권한 실제 세션 검증 순서로 진행할 가치가 있다. native Wayland/GPU/Orca/태블릿/실제 OCIO 미설치 환경은 별도 gate로 둔다.

## 2.4. 7차 연구 진행 상태

| 연구 | 추가 증거 | 다음 gate |
| --- | --- | --- |
| [AI 도메인 통합](AI-DOMAIN-INTEGRATION-FIXTURE.ko.md) | 실제 Runtime/CalculatorSession을 동시에 실행, 14/14 | 별도 프로세스 typed transport, UI 승인/인증 |
| [검색 watcher 통합](SEARCH-WATCHER-INTEGRATION-FIXTURE.ko.md) | 실제 inotify→persistent FTS5, overflow 후 정확한 재대조 및 reopen | 여러 scope·동시 scan·권한·대규모 benchmark |
| [Landlock](LANDLOCK-RUNTIME-CAPABILITY.ko.md) | ABI probe ENOSYS, child no_new_privs 적용 성공 | 지원되는 실제 환경에서 파일 권한 enforcement; 미지원 시 fail closed |
| [pidfd supervision](PROCESS-SUPERVISION-PIDFD.ko.md) | 실제 child 종료 0/7, timeout 후 SIGTERM -15 | 실제 systemd user session/daemon readiness·재시작 |
| [PSS 계측](MEMORY-PSS-BASELINE-FIXTURE.ko.md) | 실제 smaps_rollup, 32MiB allocation에 +32780KiB | 실제 Qt/쉘/daemon 및 장시간 반복 |

다음 우선 연구는 (1) #15/#16 실제 별도 프로세스 JSON Lines typed IPC fixture, (2) Candy Store 선언형 패키지의 bounded staging/no-clobber publish 및 실제 trust 검증, (3) MallowKit theme token/SettingsSchema·libadwaita/libcosmic adaptive 계약, (4) inotify→FTS 여러 scope 및 scan 중 변경 재대조, (5) 실제 #14 최신 head capability와 regression의 재검토, (6) D-Bus owner/lease 및 event transport fixture. Landlock, 실제 systemd user session, Wayland/GPU/태블릿/Orca 등의 실험은 지원 환경을 확보한 후 검증한다. 새로운 연구의 상당 부분은 이전 문서의 구현 티켓을 직접 시험하는 방향으로 진행한다.

## 2.5. 8차 연구 진행 상태

| 연구 | 추가 증거 | 다음 gate |
| --- | --- | --- |
| [실제 AI 두 프로세스](AI-PROCESS-TRANSPORT-FIXTURE.ko.md) | #15 원본 serve와 #16 실제 CalculatorSession wrapper를 별도 child로 실행, 15/15 | 인증된 model/host 연결, 실제 UI 승인, async/timeout/child exit |
| [서명·테마 게시](THEME-STAGING-SIGNED-PUBLISH.ko.md) | 실제 Ed25519 유효/변조 및 renameat2 no-clobber 5개 | 전체 archive/manifest validator, TUF library, journal·동시 설치 |
| [D-Bus owner](DBUS-OWNER-LIFETIME-FIXTURE.ko.md) | 실제 private bus 두 연결의 RequestName/ReleaseName/disconnect | signal 수신·지연 응답·bus epoch 및 실제 서비스 |
| [MallowKit token](MALLOWKIT-TOKEN-SOURCE-VERIFICATION.ko.md) | 실제 core/JSON 4개 blob 일치, 48 정상/6 거부, tint 포함 대비 | SettingsSchema adapter, 실제 Qt semantic role/focus/IME |
| [신규 #18](MALLOW-COMPAT-PHASE0-REVIEW.ko.md) | core/CLI/tests 정적 검토, compatibility-contract CI success, 공통 failure | 실제 plan identity 및 engine compatibility, 전체 CI baseline |

다음 연구는 (1) #18 실제 원본 offline tests 및 plan 이후 파일/엔진 identity 변경 fixture, (2) #15/#16 private pipe fixture의 timeout/EOF/oversized/worker restart/approval revocation, (3) MallowKit의 실제 SettingsSchema/ThemeSnapshot mapping 및 libcosmic 세부 코드, (4) D-Bus NameOwnerChanged/late reply 실험, (5) 실제 검색 multi-scope/scan 중 rename/overflow 및 persistent FTS, (6) TUF client/metadata expiry/rollback과 package staging fault injection, (7) #14 최신 head 및 공통 CI 실패 원인 분석. #18의 신규 adapter가 기존 연구 11을 구현하기 시작했으므로 중복 planner 작성은 피한다. 물리 GPU/Wayland/IME 및 강제 격리는 실제 환경에서 계속 별도 검증한다.

## 2.6. 9차 연구 진행 상태

| 연구 | 확보한 증거 | 다음 gate |
| --- | --- | --- |
| [Compat 실행 대상](COMPAT-PLAN-IDENTITY-FIXTURE.ko.md) | 실제 #18 core.py blob 일치, 12/12, 동일 경로 교체 후 Plan 동일 | 사용자 승인 대상 identity, exact app ref, 실제 엔진 |
| [Compat 메모리/유휴 정책](COMPAT-RESOURCE-HEADROOM-FIXTURE.ko.md) | 실제 resources.py blob 일치, 18/18, host available 4743 MiB vs cgroup max-current 3532.38 MiB | cgroup ancestor/namespace, actual runtime supervisor와 계측 |
| [AI IPC 장애](AI-IPC-FAILURE-RECOVERY-FIXTURE.ko.md) | 실제 #15 child 12/12 (부분 frame, EOF, restart, old token, fatal oversize), 지연 합성 child | #15/#16의 authenticated async transport 및 timeout unknown outcome |
| [CI 공통 실패](CI-BASELINE-FAILURE-TRIAGE.ko.md) | 세 head에서 동일 실패 signature, 원본 DND test/helper 및 #10/#12 수정 후보 비교 | 실제 통합 후보에서 DND/DeviceState/QML loop 및 전체 CI |
| [D-Bus 신호](DBUS-NAME-OWNER-SIGNAL-FIXTURE.ko.md) | private bus에서 실제 NameOwnerChanged 4개 관측 | 실제 late reply와 bus restart, typed library subscription |

다음 권고 순서: (1) #10/#12의 공통 수정 후보를 실제 통합 후보에서 검증하고 QML binding cycle 원인 파악, (2) #18 compatibility planner와 앱 인벤토리의 identity/version/실제 상태 계약 및 engine별 테스트, (3) cgroup v2 ancestor/read-only resource capability와 supervisor lease, (4) #15/#16 typed request/response async 장애 복구, (5) 검색 다중 scope와 scan 중 mutation/reconciliation, (6) theme staging fault injection 및 TUF 검증 라이브러리, (7) 최신 #14 head의 실제 diff와 capability 및 기존 연구 대조. 공통 CI 실패를 해결하는 production PR의 작업은 #17 연구 문서와 분리한다. 실제 hardware/Wayland/IME/강제 격리 및 실제 호환 엔진 환경은 여전히 별도 gate다.

## 2.7. 10차 연구: #17 병합 이후 최신 기준 (2026-12-07)

이전 12월 4일 우선순위는 당시 #9~#18을 대상으로 한 역사적 기록이다. 자체 compositor와 앱 개발이 진행된 현재에는 다음 순위를 우선한다. [새 통합 기준점](INTEGRATION-REFRESH-20261207.ko.md)에서 main 366e7d9 및 관심 PR 9개를 재조회했다. 기존 기능을 다시 기획하기보다 통합 및 증거 수준을 올린다.

| 연구 | 실제 확보한 증거 | 다음 gate |
| --- | --- | --- |
| [EGL readback](EGL-READBACK-BASELINE-20261207.ko.md) | Mesa llvmpipe pbuffer 실제 RGBA/방향, 1080p 1.668ms, 4K 7.253ms 중앙값 | #432 실제 Smithay render/map/convert/copy/present 계측 및 물리 GPU/GBM |
| [VKMS](VKMS-PRESENTATION-STATE-RESEARCH.ko.md) | #424/#401 정적 비교, 독립 2380 상태 전이 | 실제 completion/lock epoch, hotplug/VT, 최신 통합 head |
| [파일 handoff](FILE-OPEN-DESCRIPTOR-HANDOFF.ko.md) | #442 경계 정적 확인, 실제 descriptor vs pathname 교체 및 symlink pinning | 외부 앱/Portal FD·경로 비교, 요청 결과/실제 open 구분 |
| [통합 재기준](INTEGRATION-REFRESH-20261207.ko.md) | #17 merged, 관심 PR 9개 파일 교집합, 7개 기준 check-runs | stack 선행 병합 순서, 실제 통합 CI, 최신 실패 로그 |

다음 연구 우선순위: (1) 자체 compositor의 실제 render/DRM output lifecycle, libseat/VT 및 잠금 불변식, (2) 녹화/capture의 frame lease·encoder backpressure, (3) 다중 출력 geometry/scale 및 adaptive tiling과 창 복원, (4) native 파일 관리자 통합 및 preview/외부 앱 handoff, (5) GPU/메모리 자원 관리와 실제 제작 앱, (6) 최신 main의 AI/Compat/네이티브 앱 구현 재검토. Rust/DRM/실제 Qt/물리 GPU는 현재 연구 환경에 없으므로 별도 증거 gate. 기존 #17의 병합된 기록은 유지한다.

## 2.8. 11차 연구: DMA-BUF 직접 합성·녹화·파일 쓰기·세션 감독

#455는 open 상태이고 기준 main 366e7d9 유지 확인. 신규 #444/#456/#449와 #412를 대조하여 이전 연구 이후 등장한 구현을 다시 제안하지 않는다.

| 연구 | 실제 증거 | 다음 gate |
| --- | --- | --- |
| [DMA-BUF·fence](DMABUF-FENCE-CAPABILITY-PROBE.ko.md) | Mesa EGL import/modifier 광고, native fence/export 미광고, device 1개 software, render node null | 실제 VKMS buffer/format/bind, explicit fence, wait fallback 및 physical GPU |
| [녹화 timeline](RECORDING-ENCODER-TIMELINE-FIXTURE.ko.md) | 실제 VP8 15fps·15 frames·1초, 색 순서 유지, Linux pipe 64KiB partial write/EAGAIN | 실제 #412 worker/encoder stall/lock/capture, full desktop benchmark |
| [파일 쓰기 dirfd](FILE-MUTATION-DIRFD-LIFETIME.ko.md) | 실제 dirfd는 이동된 원래 폴더를 참조, no-replace EEXIST 및 기존 내용 보존 | #456/#454/#443 통합·사용자 snapshot·postcondition |
| [세션 SIGCHLD](SESSION-SIGCHLD-PIDFD-PROBE.ko.md) | 일반 Python 10 threads에서 기대 실패 기록, -S 1 thread에서 blocked/unblocked와 pidfd readiness/exit 7 확인 | #449 conditional poll CI, 선택적 pidfd 및 실제 로그인 세션 |

다음 연구 순서: (1) #444의 DMA-BUF 및 producer fence/scanout ownership을 실제 지원 장치에서 검증, 대기 시간을 stage별 분리. (2) #412 녹화의 bounded worker, encoder kill 및 incomplete file publish 회귀, capture와 display resource lifetime. (3) #445/#448 타일링 순서와 크기 hint 변경, 다중 출력 좌표·회전·scale. (4) #453의 lock/session sleep guard 및 #449 supervision 실제 통합. (5) #451/#454/#456 파일 탐색 상태와 no-clobber·검색·탭별 generation; #452 Wine 환경 초기화 정책. (6) DRM/libseat/libinput/VT/hotplug 및 실제 GPU/Wayland/Qt/IME. 각 항목은 최신 PR과 중복을 점검하고 필요한 fixture만 추가한다.

## 2.9. 12차 연구: 다중 출력·페이지 타일링·물리 DRM Lease·인코더·복사

기준 main 366e7d9 및 #455 open 확인. #460/#464/#461/#463의 새 구현을 반영한다. 특히 #461/#463은 같은 9개 경로를 수정하는 두 파일 복사 후보이므로 하나의 계약을 통합하고 중복 병합을 피한다.

| 연구 | 확보한 증거 | 다음 gate |
| --- | --- | --- |
| [다중 출력 clock](MULTI-OUTPUT-FRAME-CLOCK-MODEL.ko.md) | #392 source, 실제 산술·독립 60/144Hz scheduler 2/5ms 모델 | per-output actual present 및 shared resource fairness |
| [viewport 경계](VIEWPORT-OUTPUT-CLIPPING-FIXTURE.ko.md) | 59697개 rounding 경우 및 parked/popup overlap 모델 | #464 popup/subsurface/다중 출력 실제 Wayland |
| [DRM Lease](DRM-LEASE-REVOCATION-CONTRACT.ko.md) | #460 실제 source 정적 grant/revoke 검토 | fake host, 실제 idle connector 및 pending flip/철회 |
| [encoder probe](HARDWARE-ENCODER-RUNTIME-PROBE.ko.md) | FFmpeg hardware encoder 3종 발견·실제 실패, VP8 성공 | 실제 지원 GPU 및 encode+decode, 색 공간/버퍼 수명 |
| [파일 복사 후보](FILE-COPY-PUBLICATION-CANDIDATES.ko.md) | #461/#463 실제 source 비교, anonymous publish/EEXIST/close, sparse 16MiB의 allocation 4KiB→16MiB | 통합 API, directory fsync, fallback 및 fault injection |

다음 우선순위: (1) #461/#463 중복 통합 및 #454/#456/#443 상태 계약, 실제 metadata/sparse·cross-filesystem·fault injection. (2) #460 DRM lease host mock과 실제 장치 grant/revoke, #444 fence 및 VT/libseat 별도 native backend. (3) #464 viewport popup/subsurface 및 capture/hit test, mixed scale/hotplug/refresh. (4) #453 session sleep/lock 및 #449 실제 감독 통합. (5) #452 최신 Wine prefix 생성/초기화와 실제 filesystem isolation, #450 clipboard idle 이벤트 및 #462 launcher 검색 상태를 최신 구현에 맞춰 검토. (6) GPU encoder 실기기, XWayland/IME/접근성 및 성능. 현재 연구 환경에서는 cargo, 실제 DRM 노드와 하드웨어 encoder runtime이 없다. 모델·OS syscall·실제 제품/장치 검증을 구분한다.

## 2.10. 13차 연구: 파일 복사 최적화·클립보드·Wine·Damage·독립 세션

최신 main a976818e, #450/#452 merged, #455 open 확인. #475는 #456/#463 기반 통합 후보로 #461 및 #454는 미포함. #468 move는 #461 기반이므로 통합 API 선정 후 재검증. #471은 #460 기반의 opt-in native libseat/libinput 후보이며 기존 lease와 구분.

| 연구 | 실제 증거 | 다음 gate |
| --- | --- | --- |
| [희소 복사](SPARSE-COPY-STRATEGY-FIXTURE.ko.md) | 32MiB 실제 파일, SHA-256 일치, sparse 8KiB 보존 vs dense/range 32MiB, FICLONE EOPNOTSUPP, 실제 EXDEV | #475/468 통합 및 sparse/reflink/metadata/fault tests |
| [클립보드 timer](CLIPBOARD-BOOTTIME-TIMER-FIXTURE.ko.md) | BOOTTIME absolute timer 약 80ms, count 1, periodic count 6, disarm | #450 실제 helper 및 suspend/lock/privacy |
| [Wine flock](WINE-PREFIX-FLOCK-LIFETIME.ko.md) | 독립 child 7개 관측, shared/exclusive/dup 및 비협력 writer | #452 실제 Wine·detached child, 안전 backup 조건 |
| [Damage History](DAMAGE-HISTORY-BUFFER-AGE-FIXTURE.ko.md) | 2/3-buffer 독립 100-frame model, current-only 98/97 mismatch, history 0 | #444/#460/#471 actual renderer pixel reference 및 lock/lease |
| [독립 seat](NATIVE-SEAT-DEVICE-LIFETIME.ko.md) | #471 actual source, dup flag 및 pipe FD lifetime, libseat/device unavailable | native feature/MSRV 및 실제 VT/pause/DRM/input |

다음 우선순위: (1) #475와 #468의 파일 작업 상태/탭/복사·이동·휴지통 통합, filesystem별 실제 최적화 및 metadata 계약. (2) #471과 #460의 권한 owner 및 session pause, physical KMS/GBM/hotplug 통합. (3) #467 viewport 밀도/직접 페이지 탐색 및 gesture physics, popup/subsurface/lock. (4) #476 ProcessHost generation 캐시와 #431 종료 보호의 실제 최신 상태, 큰 process tree의 비용 및 stale row/token. (5) #462/#474 launcher 검색/preview 및 #465 파일 종류 검증, 다중 scope freshness. (6) Wine lifecycle/clipboard sleep·lock 및 실제 앱 호환성. (7) Damage History의 actual pixel correctness, shader sampling/blur/HDR 및 실제 GPU/encoder stage timing. 이번 환경에는 cargo/libseat/DRM/evdev 및 물리 GPU가 없어 실제 통합/장치 검증은 별도 gate로 유지한다.

## 2.11. 14차 연구: 휴지통 복구·썸네일·프로세스·제스처·효과 damage

main a976818e 및 #455 open 확인. #514는 #475 이후 최신 탐색 탭 통합 후보, #484와 #486은 휴지통 대체 저장소, #486→#495→#505는 표준 형식/GUI/일괄 이동 stack. #490→#509 썸네일, #485→#492→#512 viewport swipe 및 #476의 최신 cache generation 변경을 반영한다.

| 연구 | 확보한 증거 | 다음 gate |
| --- | --- | --- |
| [휴지통 복구](TRASH-RECOVERY-STATE-FIXTURE.ko.md) | 실제 child 중단 5지점, 원본/휴지통 payload 중 하나 및 inode 보존; info-only 모호성 | 한 저장소 통합, orphan/충돌/실제 power-loss |
| [썸네일·탭](THUMBNAIL-TAB-SOURCE-VERIFICATION.ko.md) | 실제 두 Python blob 일치, 14/14, PNG URL 87742 bytes | Qt/Blender/host worker 및 읽기/쓰기 identity |
| [프로세스 캐시](PROCESS-CACHE-IDENTITY-FIXTURE.ko.md) | #476 원본 정적 검토, 실제 공백/괄호 comm과 starttime, child pidfd exit | #431 통합/신원·권한·Qt notify 및 실제 성능 |
| [swipe cadence](VIEWPORT-GESTURE-SAMPLING-RESEARCH.ko.md) | 동일 -1410px/40ms 합성 입력에서 cadence별 settle page 2/2/2/1 | 실제 libinput timestamp, time-based smoothing 비교 |
| [blur halo](BLUR-DAMAGE-HALO-FIXTURE.ko.md) | 실제 SciPy 128² filter, dirty-only 612 mismatch, radius+halo bitwise 일치 | 실제 GPU sampling/효과 graph 및 lock generation |

다음 우선순위: (1) #483 GBM modifier negotiation, #491 udev/hotplug, #502 VT resume 및 #511 stale event drain의 최신 stack 통합/실제 장치 lifetime. (2) #513 cgroup/PSI 진단의 실제 scope/ancestor 및 resource budget. (3) #503 Wine backup/restore와 #480 고정 엔진, #487 DXVK/VKD3D 검사 및 실제 사용자 환경 보호. (4) #490/#509 Blender thumbnail/visible queue 및 #514/#505 파일 작업 통합, 자연 정렬 #515의 Unicode/숫자 비교. (5) #506/#508 clipboard worker 및 #510 Portal 병렬 진단의 실제 bounded IO/latency. (6) #493/#494 메모 검색 batch 및 restore JSON budget, #498 통합 검색 공정성. (7) 실제 shader/VT/Qt/Wayland/IME/접근성 및 전체 CI. 기존 12~13차 미검증 gate는 그대로 유지한다.

## 3. 공개 소스 연구의 깊이를 올리는 방식

- upstream의 stable tag/commit을 고정하고 해당 파일·함수·프로토콜 메시지까지 확인한다. 문서에서 구현 사실과 단순 feature claim을 분리한다.
- 기존 Marshmallow의 같은 기능이 있는지 먼저 찾고, 현재 head/경로와 API 계약을 비교한다. 기능이 이미 구현된 경우 재작성보다 통합 테스트·경계 검증·성능 계측으로 전환한다.
- 공개 소스의 라이선스 및 upstream 기여 규칙을 확인한다. 원본 코드를 도입하는 경우 라이선스 호환·고지·배포 조건을 별도 검토한다. 독립 계산/문서 연구는 소스 복사와 구분한다.
- 실험은 reproducible fixture/입력/환경/정확한 결과와 실패 사례를 기록한다. 합성 모델은 실제 제품 성능·호환성·보안의 증거가 아니다.

## 4. 우선 실행 패키지

**다음 순서로 작은 검증 가능한 연구를 권고한다.**

A. PR #9~#16의 현재 head와 test contract를 다시 대조하고, 겹치는 파일 및 위험 항목을 최신화한다.
B. #15/#16 계산기 preview-only broker와 파일 작업 failure harness를 실제 로컬 fixture로 검증한다.
C. 합성 한글 검색 benchmark와 GLB/thumbnail 악성 입력 corpus, MallowKit role/IME 회귀를 작성한다.
D. 실기기 한 대에서 기존 Plasma 기준선 → standalone 5종 후보 → GPU/입력/IME/전원 측정 순으로 진행한다.
E. 위 근거에서 필요성이 확인된 경우만 앱·스토어·OS 배포 연구로 확장한다.

## 5. 나중에 REA/상용 OS 비교가 유용한 지점

공개 문서와 직접 관찰로 충분한 작업은 역공학 없이 진행한다. 상용 플랫폼의 실제 내부 구현이 필수 질문이 된 경우에만, 정당한 접근 권한·라이선스/법적 조건과 독립 구현 경계를 확인한 뒤 별도 연구를 제안한다.

| 연구 대상 | 확인하고 싶은 차이 | 우선 수행할 공개 대안 |
| --- | --- | --- |
| macOS/iOS의 중단 가능한 모션 | 전환 취소 시 위치/속도/공유 요소 및 입력 ownership | SwiftUI/Core Animation 공개 API·관찰 가능한 motion 비교, AndroidX/AOSP 및 #11 |
| macOS/visionOS의 유리 재질 | 투과/굴절/텍스트 legibility의 품질 정책 | Qt RHI·Wayland background effect, 자체 shader 모델 및 실제 픽셀 측정 |
| Windows DWM/DirectComposition | 창 resize/snap transition·frame pacing·HDR pipeline | 공개 API 및 PowerToys/Gamescope/KWin, presentation 측정 |
| One UI/Good Lock/DeX | 편집 가능한 모듈 및 폼팩터 전환·멀티윈도우 UX | 공식 제품 기능·사용자 조작, AOSP WM Shell, MallowKit |
| Apple Continuity/AirDrop | 기기 간 handoff 및 사용자 동의/실패 복구 | KDE Connect D-Bus와 공개 네트워크/권한 표준 |
| Spotlight/Quick Look | 검색 provider UX·파일 preview 응답성 | KRunner/Baloo/Haiku/SQLite·thumbnail PoC |

이 목록은 상용 바이너리를 분석했다고 주장하지 않는다. 접근 제한 우회, 독점 코드/자산 복사, 비밀 추출을 연구 목표로 삼지 않는다.

## 6. 연구 종료 기준

각 연구를 다음 네 단계로 표시한다: **문헌/소스 확인 → 독립 모델/fixture → 실제 제품 통합 테스트 → 실제 대상 장치 측정**. 검증되지 않은 단계는 미완료로 둔다. 공개 소스의 모든 영역을 완전히 조사했다는 표현은 사용하지 않는다.
