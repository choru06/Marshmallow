# 공개 기술 후속 연구 및 알고리즘 검증 색인 (`docs/research/`)

[상위 문서 목차](../README.ko.md) · [기술 흡수·독립 데스크톱 확장 전략](../OS-TECHNOLOGY-STRATEGY.ko.md) · [첫 기술 연구 리포트](../archive/OS-TECHNOLOGY-RESEARCH-20261204.ko.md) · [병렬 PR 메모 통합 아카이브](../archive/README.ko.md)

REA나 폐쇄 바이너리 없이 공개 소스, 공식 API, 명세 및 마시멜로의 실제 소스에서 조사한 결과다. 문서마다 출처, 현재 코드와의 중복 여부, 적용 계약, 구현 티켓, 재현 계산 및 검증 범위를 구분했다. 원본 OS 코드/자산을 복사하지 않는다.

| 연구 | 실행한 검증 | 후속 작업 |
| --- | --- | --- |
| [01 검색·파일·3D 에셋](SEARCH-ASSET-INDEX.ko.md) | SQLite 3.46.1 FTS5 14개 질의·tokenizer 조합 | SR-01–06: LauncherLogic 보존, Baloo/opt-in 인덱스, 썸네일 worker |
| [02 Wayland 창·독립 세션](WAYLAND-WORKSPACE-STATE.ko.md) | 합성 Niri 이벤트 7개 시나리오 | WIN-E01–06: #14 event reducer, workspace, portal·lock |
| [03 모션·렌더 정밀도](RENDER-MOTION-PRECISION.ko.md) | 4개 주사율 spring 계산, retarget, 분수 배율 12조합 | MOT-P01–03 / MAT-P01–03: #11·#12 비교, 실제 presentation/HDR |
| [04 MallowKit·재질·테마](MALLOWKIT-THEME-CONTRACT.ko.md) | 기존 팔레트 8개 × 역할 3 × 표면 3 × 배경 2 × opacity 3 = 432개 대비 계산 | KIT-C01–04 / EXT-C01–02: 공용 theme snapshot, #13 HCT, 안전한 theme package |
| [05 배포·복구·공급망](RELEASE-RECOVERY-SUPPLY-CHAIN.ko.md) | 두 합성 ZIP 재현성 모델 A/B | REL-01–06: 실제 release hash, 버전 이전, 복구 및 서명 검증 |
| [06 시스템 서비스](SYSTEM-SERVICE-EVENT-CONTRACTS.ko.md) | owner/revision 3개, 미디어 진행률 3개 합성 사례 | SYS-01–07: Rust 서비스/DeviceState, 장치·전원·알림·MPRIS |
| [07 파일 트랜잭션·문서 백업](FILE-TRANSACTIONS-AND-DATA.ko.md) | 실제 WAL SQLite backup 및 O_NOFOLLOW fixture | FILE-T01–05: 파일 작업·휴지통·문서 백업 |
| [08 AI 권한·lease 수명](AI-BROKER-CAPABILITY-LIFETIME.ko.md) | 실제 AF_UNIX SO_PEERCRED/SCM_RIGHTS·파일 교체/삭제 | AI-B01–06: broker transport·revocation·파일 권한 |
| [09 자원 압력·스케줄링](RESOURCE-PRESSURE-AND-SCHEDULING.ko.md) | PSI delta 및 16개 합성 hysteresis sample | RES-P01–06: 관측·scope·실제 성능 비교 |
| [10 Creator Workspace](CREATOR-ASSET-PIPELINE.ko.md) | GLB envelope 5개 및 texture budget 4종 | CR-01–06: 안전한 preview·Blender·색 관리 |
| [11 앱 호환·한글 입력](APP-COMPATIBILITY-AND-INPUT.ko.md) | UTF-8/UTF-16 offset 12개 경계 | APP-C01–03 / IME-C01–03: 실행·활성화·IME·펜 |
| [12 기기 연동·RDP](CONNECT-REMOTE-SESSION.ko.md) | #9 고정 head 정적 검토 및 밝기 복원 4개 모델 | CON-R01–04 / CON-K01–03: 연결·credential·KDE Connect |
| [13 최신 PR 통합 위험](INTEGRATION-REFRESH-20261204.ko.md) | #9–#16 최신 head의 실제 변경 경로 및 교집합 재계산 | INT-R01–05: 공통 계약 및 통합 후보 |
| [14 AI 브로커 로컬 IPC](AI-BROKER-LOCAL-FIXTURE.ko.md) | 별도 프로세스 AF_UNIX 연결 10개 요청, 모두 기대값 일치 | AI-B01/B02/B04: 실제 #15/#16 app transport와 UI 승인 |
| [15 파일 저장 중단 경계](FILE-CRASH-BOUNDARY-FIXTURE.ko.md) | 별도 child 중단 3개 및 no-clobber 1개 실제 시험 | FILE-F01–04: 실제 설치/파일 작업, 장애 주입 |
| [16 검색 규모 벤치마크](SEARCH-SCALE-BENCHMARK.ko.md) | SQLite 1k/10k/100k 및 prefix index A/B | SR-03/SR-06: persistent DB와 실제 provider |
| [17 프레임 스케줄링·Jank](FRAME-SCHEDULING-AND-JANK.ko.md) | KWin v6.6.0 소스·AOSP/Qt 명세, 120Hz 합성 queue 모델 | MOT-F01–05: 기존 motion_report와 실제 presentation 계측 |
| [18 재질 블러·알파·GPU 예산](MATERIAL-BLUR-ALPHA-BUDGET.ko.md) | SciPy 25×25 Gaussian CPU A/B, 알파 합성 및 픽셀 비용 계산 | MAT-B01–05: 기존 4종 QSB, local texture, native blur 구분 |
| [19 접근성·grapheme](ACCESSIBILITY-SEMANTICS-GRAPHEMES.ko.md) | #16 QML 정적 대조, 실제 Unicode 7개 segmentation | AX-01–06: 실제 Qt tree, Orca, IME, AI scope |
| [20 아일랜드 Live Activity](ISLAND-ACTIVITY-LIFECYCLE.ko.md) | 독립 Python 상태 모델 12개 assertion | ACT-01–06: 기존 Island/Timer/Media 보존, producer lifecycle |
| [21 GLB accessor 검증](GLTF-ACCESSOR-VALIDATION.ko.md) | 실제 trimesh box GLB decode, 10개 metadata preflight 사례 | CR-V01–05: 참조 validator, worker 격리 및 GPU preview |
| [22 터미널 PTY](TERMINAL-PTY-STREAM-LIFECYCLE.ko.md) | 실제 PTY child SIGWINCH/exit/EIO 및 14 byte UTF-8 stream | TERM-01–05: terminal engine, parser, 접근성 및 세션 |
| [23 FTS5 일관성·복구](FTS-PERSISTENCE-CONSISTENCY.ko.md) | 실제 WAL DB, 2개 연결, 별도 child 미commit 종료, rebuild | SR-D01–04: migration/index synchronization 및 실제 disk |
| [24 테마 ZIP 사전 검증](THEME-ARCHIVE-PREFLIGHT.ko.md) | 실제 ZIP 12개 판정 | EXT-Z01–05: 안전한 staging, asset decode 및 TUF |
| [25 실제 Native Intent 검증](NATIVE-INTENT-SOURCE-VERIFICATION.ko.md) | #16 두 원본 blob hash 일치, 19/19 실제 offline 시험 | AI-I01–03: #15 transport 및 host-only approval 연결 |
| [26 펜·입력 예측](PEN-INPUT-PREDICTION.ko.md) | 3개 경로 23 sample, 7개 pressure, 24개 좌표 왕복 | INPUT-P01–05: visual-only 예측 및 실제 태블릿 |
| [27 텍스처 캐시 수명](TEXTURE-CACHE-RESOURCE-LIFETIME.ko.md) | 실제 PNG decode 및 2/4MiB LRU 모델 | CACHE-01–05: Qt resource lifetime 및 실제 GPU/메모리 |
| [28 실제 NotesStore 검증](NOTES-STORE-SOURCE-VERIFICATION.ko.md) | #16 원본 blob 일치, 실제 SQLite 두 연결 18/18 | NOTE-01–04: host/QML 초안 보존, backup/migration |
| [29 실제 AI 프로토콜 검증](AI-PROTOCOL-SOURCE-VERIFICATION.ko.md) | #15 원본 3개 blob 일치, 실제 serve/Runtime 22/22 | AI-I01/02: #16과 host-only IPC 통합 |
| [30 inotify 파일 감시](INOTIFY-INDEX-RECONCILIATION.ko.md) | 실제 kernel rename/one-sided move/watch lifetime/queue overflow | WATCH-01–04: scope 및 재대조/FTS 동기화 |
| [31 컴포지터 기능 매트릭스](COMPOSITOR-CAPABILITY-SOURCE-MATRIX.ko.md) | #14 최신 26b9c16 Rust 6개 모듈의 정적 계약 | COMP-S01–05: cargo/실제 5개 세션 |
| [32 ICC 색 관리](COLOR-PIPELINE-ICC-FIXTURE.ko.md) | 실제 LittleCMS 8색 RGB→LAB→RGB, PNG ICC 보존, transfer 계산 | COLOR-01–04: 고정밀도/OCIO/실제 출력 |
| [33 실제 AI 도메인 통합](AI-DOMAIN-INTEGRATION-FIXTURE.ko.md) | #15/#16 원본 재검증, Runtime/CalculatorSession 함께 실행 14/14 | AI-I02: authenticated IPC 및 UI 승인 |
| [34 inotify→FTS 통합](SEARCH-WATCHER-INTEGRATION-FIXTURE.ko.md) | 실제 폴더·WAL·FTS, queue overflow 후 최종 파일 검색 성공 | WATCH-I01–03: 동시 scan·scope·대규모 실험 |
| [35 Landlock 지원 탐지](LANDLOCK-RUNTIME-CAPABILITY.ko.md) | 실제 ABI probe ENOSYS, child no_new_privs=1 | AI-B05: 지원 환경에서 실제 enforcement |
| [36 pidfd 프로세스 수명](PROCESS-SUPERVISION-PIDFD.ko.md) | 실제 child 정상/오류 종료 및 SIGTERM | REC-P01–04: systemd 및 실제 서비스 supervision |
| [37 PSS/RSS 계측](MEMORY-PSS-BASELINE-FIXTURE.ko.md) | 실제 32MiB child 할당 전후 smaps_rollup | RES-M01–03: 실제 shell/GPU 및 장시간 측정 |
| [38 실제 두 프로세스 AI IPC](AI-PROCESS-TRANSPORT-FIXTURE.ko.md) | #15 serve/#16 CalculatorSession 별도 child, 15/15 | AI-I02/I03: 실제 인증·UI 및 timeout/비동기 transport |
| [39 서명 및 테마 게시](THEME-STAGING-SIGNED-PUBLISH.ko.md) | 실제 Ed25519 및 renameat2 no-clobber 5개 사례 | EXT-Z02/Z04: 전체 검증기·TUF 및 복구 |
| [40 D-Bus owner 수명](DBUS-OWNER-LIFETIME-FIXTURE.ko.md) | 실제 private bus, 두 연결, owner 교체/종료 | SYS-01: 실제 signal/late reply 및 장치 서비스 |
| [41 MallowKit 디자인 토큰](MALLOWKIT-TOKEN-SOURCE-VERIFICATION.ko.md) | 원본 4개 blob 일치, 실제 theme_snapshot 54개 및 대비 | KIT-T01–04: semantic role·QML·SettingsSchema 연동 |
| [42 Mallow Compat #18](MALLOW-COMPAT-PHASE0-REVIEW.ko.md) | 신규 planner/CLI/tests 정적 분석 및 실제 GitHub CI 조회 | COMPAT-T01–05: 실행 identity·catalog·실제 호환성 |
| [43 Compat 실행 계획 identity](COMPAT-PLAN-IDENTITY-FIXTURE.ko.md) | 실제 core.py blob 일치, 12/12, 동일 경로 교체 시 동일 plan | COMPAT-ID01–03: 승인 대상 identity 및 실제 엔진 |
| [44 Compat 메모리/유휴 정책](COMPAT-RESOURCE-HEADROOM-FIXTURE.ko.md) | 실제 resources.py blob 일치, 18/18 및 host/cgroup 읽기 | RES-C01–04: scope/ancestor 및 trusted supervisor |
| [45 AI IPC 장애 복구](AI-IPC-FAILURE-RECOVERY-FIXTURE.ko.md) | 실제 #15 child 및 합성 늦은 응답 12/12 | AI-F01–03: generation, async I/O 및 unknown outcome |
| [46 공통 CI 실패 분석](CI-BASELINE-FAILURE-TRIAGE.ko.md) | main/#17/#18 9개 실제 실패 job 로그, #18 19 tests 성공 | CI-T01–04: DND, DeviceState, QML binding 및 전체 회귀 |
| [47 D-Bus owner signal](DBUS-NAME-OWNER-SIGNAL-FIXTURE.ko.md) | 실제 private bus NameOwnerChanged 4개 수신 | SYS-E01–03: typed stream, late reply/reconnect, 실제 서비스 |
| [48 Apple 장인정신 마이크로디테일 연구](APPLE-CRAFT-MICRODETAILS-STUDY.ko.md) | 셸·네이티브 앱 마이크로인터랙션·접근성·타이포 비교 분석 | 모션·재질·입력·접근성 세부 다듬기 후보 |
| [49 OS 접근성·인체공학 벤치마크](OS-ACCESSIBILITY-AND-ERGONOMICS-BENCHMARK.ko.md) | 주요 OS 접근성·레이아웃·키보드·터치 벤치마크 대조 | AC-01/UX-01~04 및 MallowKit·셸 접근성 점검 참고 |
| [50 EGL readback 기준선](EGL-READBACK-BASELINE-20261207.ko.md) | 실제 Mesa software EGL 3해상도 RGBA readback/방향 확인, 12회 timing | GPU-R01–04: #432 실제 stage timing, physical GPU/GBM |
| [51 VKMS presentation·lock epoch](VKMS-PRESENTATION-STATE-RESEARCH.ko.md) | #424 실제 Rust 정적 대조, 독립 모델 2380전이/163상태 | VKMS-R01–04: 통합 및 실제 page flip/lock/hotplug |
| [52 파일 descriptor handoff](FILE-OPEN-DESCRIPTOR-HANDOFF.ko.md) | #442 실제 소스 정적 비교, O_PATH 실제 inode 교체/링크 시험 | FILE-H01–04: Qt/Portal 외부 앱 handoff |
| [53 최신 통합 기준](INTEGRATION-REFRESH-20261207.ko.md) | #17 병합 확인, 관심 PR 9개 경로 교집합과 head CI 비교 | 최신 stack 통합 및 실제 회귀 |
| [54 DMA-BUF·fence capability](DMABUF-FENCE-CAPABILITY-PROBE.ko.md) | #444 정적 대조, 실제 Mesa EGL 확장·device 조회 | GPU-D01–04: 실제 import/submit/fence/scanout |
| [55 녹화 encoder timeline](RECORDING-ENCODER-TIMELINE-FIXTURE.ko.md) | 실제 VP8 WebM 15 frames/1초 및 pipe partial write/EAGAIN | REC-V01–04: Rust worker/lock/stall 및 실제 성능 |
| [56 파일 변경 dirfd 수명](FILE-MUTATION-DIRFD-LIFETIME.ko.md) | 실제 directory rename·mkdir·no-clobber syscall | FILE-M01–04: #456/#454/#443 통합 |
| [57 SIGCHLD·pidfd](SESSION-SIGCHLD-PIDFD-PROBE.ko.md) | 실제 단일 thread masked/unmasked child 종료·wakeup 비교 | REC-S01–04: #449 회귀·선택적 pidfd 경로 |
| [58 다중 출력 프레임 클록](MULTI-OUTPUT-FRAME-CLOCK-MODEL.ko.md) | #392 소스 및 mHz 산술, 60/144Hz 공유 서버 모델 | OUT-C01–04: 실제 출력별 pacing/경합 |
| [59 viewport 출력 경계](VIEWPORT-OUTPUT-CLIPPING-FIXTURE.ko.md) | #464 소스, 59697 분수 배율 사례, popup/parked geometry | VIEW-01–03: 실제 multi-output 및 clipping |
| [60 DRM Lease 수명](DRM-LEASE-REVOCATION-CONTRACT.ko.md) | #460 실제 소스 정적 검토, grant/revoke/cleanup 계약 | LEASE-01–04: fake host 및 실제 장치 |
| [61 하드웨어 인코더](HARDWARE-ENCODER-RUNTIME-PROBE.ko.md) | 실제 NVENC/QSV/VAAPI 초기화 실패 및 libvpx 성공 | ENC-H01–04: 실제 device/format/import/encode |
| [62 파일 복사 후보](FILE-COPY-PUBLICATION-CANDIDATES.ko.md) | #461/#463 정적 비교, 실제 O_TMPFILE link 및 sparse allocation | COPY-I01–04: 한 구현 통합, 내구성 및 파일시스템 |
| [63 희소 파일 복사 최적화](SPARSE-COPY-STRATEGY-FIXTURE.ko.md) | 실제 32MiB sparse/dense/range/reflink 및 EXDEV | COPY-S01–04: #475 통합, filesystem별 최적화 |
| [64 클립보드 BOOTTIME timer](CLIPBOARD-BOOTTIME-TIMER-FIXTURE.ko.md) | #450 merged, 실제 timerfd absolute/periodic/disarm | CLIP-E01–04: 제품 만료/lock/suspend |
| [65 Wine prefix flock 수명](WINE-PREFIX-FLOCK-LIFETIME.ko.md) | #452 merged, 실제 shared/exclusive/dup 및 비협력 writer | WINE-L01–04: 실제 Wine lifecycle·backup |
| [66 Damage History](DAMAGE-HISTORY-BUFFER-AGE-FIXTURE.ko.md) | #444 age=0 검토, 2/3-buffer 100-frame pixel 모델 | DMG-01–04: 실제 Smithay/renderer correctness |
| [67 독립 libseat 세션](NATIVE-SEAT-DEVICE-LIFETIME.ko.md) | #471 소스 정적 비교, 실제 dup/status/descriptor flag 시험 | SEAT-N01–04: native feature 및 실제 seat/VT |
| [68 휴지통 복구 경계](TRASH-RECOVERY-STATE-FIXTURE.ko.md) | #484/#486 비교, 실제 child 중단 5지점 및 inode 보존 | TRASH-R01–04: 저장소 통합, orphan/충돌 및 실제 FS |
| [69 썸네일·탭 실제 원본](THUMBNAIL-TAB-SOURCE-VERIFICATION.ko.md) | #509/#514 두 blob 일치, 14/14 실제 추가 assertion | THUMB-W01–04: 실제 Qt/Blender/worker 및 쓰기 토큰 |
| [70 프로세스 캐시·신원](PROCESS-CACHE-IDENTITY-FIXTURE.ko.md) | #476 정적 검토, 실제 comm/field22/pidfd 종료 | PROC-V01–04: live identity/Qt 재진입 및 #431 |
| [71 페이지 스와이프 샘플링](VIEWPORT-GESTURE-SAMPLING-RESEARCH.ko.md) | #512 소스, 동일 이동에서 4개 event cadence의 정착 차이 | GEST-C01–04: 실제 입력 및 시간 기반 모델 |
| [72 블러 damage halo](BLUR-DAMAGE-HALO-FIXTURE.ko.md) | 실제 SciPy filter, dirty-only 612 mismatch vs halo 0 | BLUR-D01–04: 실제 shader dependency 및 GPU |

> **2026-12-07 연구 갱신:** #17 병합 이후 자체 Smithay 컴포지터 및 native 앱 개발이 급진전했습니다. 기존 12월 4일의 착수 순서는 역사적 기준이며, 이제 [최신 통합 기준](INTEGRATION-REFRESH-20261207.ko.md) 및 [백로그의 10~14차 섹션](NEXT-RESEARCH-BACKLOG.ko.md)을 우선합니다.

> **최신 반영 안내 (`2026-12-06`, `df8ca143`)**: 위 초기 연구의 여러 영역(`companion-shell/standalone/`, `compositor/` 0단계, `apps/native/`, `apps/compat/`, `mallow_agent/`)이 이후 `main`에 구현·통합되었습니다. 최신 반영 현황은 [HANDOFF.ko.md](../archive/HANDOFF-2026-12-06.ko.md)와 [VERIFICATION.md](../../VERIFICATION.md)를 함께 확인하세요.

**[다음 기술 연구 백로그](NEXT-RESEARCH-BACKLOG.ko.md)** — 17개 공개 연구 후보 및 이번 후속 검증 이후의 상태 및 14차 연구 후 남은 과제의 우선순위/환경/완료 증거 및 나중에 REA가 유용할 수 있는 상용 기술 후보.

## 후속 설계 · 프로토콜 연구 (4건)

상위 설계 문서 및 Rust 통합 테스트에서 직접 참조하는 후속 연구 문서입니다.

| 문서 | 다루는 내용 | 참조 위치 |
| --- | --- | --- |
| [STANDALONE-DESKTOP-DESIGN-2026.ko.md](STANDALONE-DESKTOP-DESIGN-2026.ko.md) | 마시멜로 독립 세션의 화면·개인화·입력 설계 및 UI 지연 실측 | [PERSONALIZATION.ko.md](../PERSONALIZATION.ko.md) |
| [SCREENCOPY-DAMAGE-TRANSFORM.ko.md](SCREENCOPY-DAMAGE-TRANSFORM.ko.md) | 전용 컴포지터 `wlr-screencopy` 손상 대기와 회전 출력 좌표 변환 | [COMPOSITOR.ko.md](../COMPOSITOR.ko.md) |
| [INPUT-REACHABILITY-AND-CONTROL-FOCUS.ko.md](INPUT-REACHABILITY-AND-CONTROL-FOCUS.ko.md) | 셸 한 손 조작 도달성과 제어 센터 포커스 소유권 | [TABLET-GESTURES.ko.md](../TABLET-GESTURES.ko.md) |
| [WINDOW-ACTION-INGRESS.ko.md](WINDOW-ACTION-INGRESS.ko.md) | 독립 세션 데몬의 창 명령·장치 명령 수신 경로 분리 | `companion-shell/standalone/rust/tests/window_ingress.rs` |

## 제3자 MIT 알고리즘 이식 · 동치 검증 기록 (`THIRD_PARTY.md` 연동 13건)

[THIRD_PARTY.md](../../THIRD_PARTY.md)에 고지된 외부 MIT 공개 알고리즘 이식본의 고정 커밋, 변형 범위 및 동치 시험 증빙입니다.

| 문서 | 원본 출처 (MIT) | 적용 대상 및 검증 내용 |
| --- | --- | --- |
| [MIT-CIVIL-CONVERSION.ko.md](MIT-CIVIL-CONVERSION.ko.md) | Howard Hinnant `date` v3.0.3 | `CivilDate.js` 그레고리력 정수 날짜 변환 동치 검증 |
| [MIT-CALENDAR-DAY-INDEX.ko.md](MIT-CALENDAR-DAY-INDEX.ko.md) | Howard Hinnant `date` 파생 | `CalendarGrid.js` 연속 월 달력 셀 인덱스 직접 계산 |
| [FAST-DEEP-EQUAL-SETTINGS.ko.md](FAST-DEEP-EQUAL-SETTINGS.ko.md) | `epoberezkin/fast-deep-equal` | `JsonValueEqual.js` JSON 설정 own-key 비교 이식 검증 |
| [MIT-TEXT-CURSOR.ko.md](MIT-TEXT-CURSOR.ko.md) | `cometkim/unicode-segmenter` | `TextTools.js` UTF-16 grapheme 커서 순회 검증 |
| [MIT-SEGMENT-CONTACT-RAY.ko.md](MIT-SEGMENT-CONTACT-RAY.ko.md) | `three.js` `Ray.intersectSphere` | `SegmentGeometry.js` 세그먼트 접촉 투영·클리핑 검증 |
| [STB-PAETH-PREVIEW.ko.md](STB-PAETH-PREVIEW.ko.md) | `nothings/stb` `stb_image.h` | `files_png_preview.py` PNG Paeth 필터 threshold 이식 검증 |
| [PNG-PAETH-UNIFORM-PREDECESSOR.ko.md](PNG-PAETH-UNIFORM-PREDECESSOR.ko.md) | 자체 후속 최적화 | 균일한 이전 행에서 Paeth→Sub 동치 최적화 검증 |
| [MIT-BEZIER-INVERSION.ko.md](MIT-BEZIER-INVERSION.ko.md) | `gre/bezier-easing` v2.1.0 | `motion.js` 3차 Bézier 기울기·역산 수렴 검증 |
| [MIT-SEARCH-LETTER-MASK.ko.md](MIT-SEARCH-LETTER-MASK.ko.md) | `farzher/fuzzysort` v4.0.2 | `LauncherLogic.js`·`TasksLogic.js` ASCII 문자 비트마스크 가속 |
| [MIT-FOCUS-RECT-CLIP.ko.md](MIT-FOCUS-RECT-CLIP.ko.md) | `three.js` r180 `Box2` | `FocusGeometry.js` 축 정렬 포커스 사각형 클리핑 검증 |
| [MIT-LIST-LIS.ko.md](MIT-LIST-LIS.ko.md) | `vuejs/core` v3.5.26 `getSequence` | `ListSync.js` 리스트 모델 LIS tail append 최적화 검증 |
| [MIT-HEX-NIBBLES.ko.md](MIT-HEX-NIBBLES.ko.md) | `@kurkle/color` | `ThemeCatalog.js` 6자리 HEX 색상 nibble 변환 검증 |
| [MIT-CONTRAST-LOWER-BOUND.ko.md](MIT-CONTRAST-LOWER-BOUND.ko.md) | `lodash` `baseSortedIndexBy` | `ThemeCatalog.js` 고정 배경 명도 대비 하한 탐색 검증 |

## 병렬 PR 설계·검증 메모 통합 안내

2026-12-08~12-10 병렬 PR 작업 중 이 폴더에 개별 초단문 파일로 추가되었던 PR별 구현·회귀 메모 335건은 [과거 리뷰·PR 기록 아카이브 (`docs/archive/`)](../archive/README.ko.md)의 도메인별 통합 문서 7종으로 병합했습니다.

## 착수 순서

1. **통합 선행:** 기존 #10, #11, #12, #13, #14의 겹치는 계약/테스트를 합쳐 실제 통합 후보 기준점을 확정한다. 별개로 진행 중인 #15/#16의 AI·MallowKit은 각 PR 승인 및 권한 계약 이후 연결한다.
2. **낮은 위험의 증분 적용:** existing LauncherLogic의 테스트를 유지한 검색 provider, ThemeSnapshot/대비 보호, event-driven device state, 진단 기록. 미지원/권한 철회 시 기존 동작으로 돌아간다.
3. **실기기 의존 과제:** 주력 컴포지터 선정, 실제 Wayland frame/입력/IME·HDR·GPU 측정, workspace restore, portal/lock, device·sleep/resume, package 배포.
4. **장기 연구:** 자체 OS 이미지, 전체 앱 생태계·AI 작업 격리, 코드 실행 확장. 실제 사용자 승인 및 보안·라이선스 평가 후 진행.

문서 안의 독립 계산/합성 모델은 실제 제품 구현·프레임 측정·보안 테스트 통과를 의미하지 않는다. 새 생산 구현은 관련 연구 ID를 PR에 적고, 기준 head, 실제 diff, upstream 출처/라이선스, 기존 회귀, 실패 복구, 환경/측정 결과를 첨부한다. 폐쇄형 OS의 내부 동작은 공개적으로 확인된 수준만 명시하며 REA 실행이나 상용 바이너리 분석은 수행하지 않았다.
