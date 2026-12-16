# 셸 컨트롤·입력·테마·위젯·알림 PR 기록

> [문서 아카이브 목차](README.ko.md) · [공개 기술 연구 목차](../research/README.ko.md) · 통합 항목: **96건**

제어 센터, 입력·초점·접근성, 테마·모션 설정, 바탕 화면 위젯, 다이나믹 아일랜드, 알림·토스트 관련 PR 설계·검증 메모 통합본입니다.

## 수록 항목

| 원본 파일명 | 요약 제목 |
| --- | --- |
| `ADJUST-KEY-OWNERSHIP.ko.md` | AdjustRow — 키 release가 포인터 트랜잭션을 종료하지 않도록 입력 소유권 분리 |
| `BUTTON-AVAILABILITY-CONTRAST.ko.md` | 고대비 비활성 버튼 — 가독성과 조작 가능 상태의 분리 |
| `CAPABILITY-PROBE-OWNERSHIP.ko.md` | Capability discovery terminal ownership |
| `COLLISION-PLAN-DEFER.ko.md` | Collision spring — discarded curve elimination |
| `COLOR-PREVIEW-PRECISION.ko.md` | Color Precision — 실제 색상과 판정의 분리 |
| `CONFIRMATION-BOUNDARY.ko.md` | Confirmation Boundary — 공통 인라인 확인/펼침 |
| `DISPLAY-IDENTIFY-PUBLICATION.ko.md` | 화면 식별 요청의 원자적 게시 |
| `DOCK-WINDOW-SCAN-AND-CPU-SAMPLING-20261208.ko.md` | 창 탐색 및 컴포지터 CPU 측정 신뢰도 (2026-12-08) |
| `EMPTY-STATE-FIXED-INPUT.ko.md` | Empty Landing — 움직이는 안내와 고정 액션 |
| `FOCUS-CLIP-CONTAINMENT.ko.md` | 포커스 수평 clipping 최적화 (Wave 7 재통합) |
| `FOCUS-CONTINUITY.ko.md` | Focus Continuity |
| `FOCUS-READING-BOUNDS.ko.md` | Shared reading bounds for keyboard focus |
| `GPU-INVENTORY-ISOLATION.ko.md` | 혼합 GPU 계측의 실패 및 장치 세대 격리 |
| `ICON-CATALOGUE-ABSOLUTE-METADATA.ko.md` | Shell original icon catalogue: skip unrelated desktop metadata |
| `IME-COMMAND-FRAMING.ko.md` | IME 명령 스트림: 프레임 경계와 과대 레코드 복구 |
| `IME-OPT-IN-LIFECYCLE.ko.md` | IME opt-in helper의 시작·종료 수명 계약 |
| `IME-PROTECTED-TEXT-BOUNDARIES.ko.md` | IME 후보 및 입력기 표시 문자열의 UTF-16 절단 경계 |
| `INPUT-CLIENT-GESTURES-AND-CARET.ko.md` | 입력 경험 통합 II — 실제 앱 제스처 전달과 읽기/편집 연속성 |
| `INPUT-CONTACT-DIAGNOSTICS.ko.md` | 입력 경험 통합 V — Sugar Contact Check: 전달 이벤트별 독립 진단 |
| `INPUT-CONTINUITY-II.ko.md` | 입력 연속성 II — 정밀 스크롤, 포커스, 펜 진단 (2026-12-09) |
| `INPUT-CONTROLLER-NAVIGATION.ko.md` | 입력 경험 통합 IV — 물리 게임패드 탐색과 의미 키의 단일 실행 |
| `INPUT-LIFECYCLE-AND-MULTIMODAL-UX.ko.md` | 입력 경험 통합: 물리 입력 수명주기와 제스처 샘플링 (2026-12-09) |
| `INPUT-OBSERVATION-NOTIFICATION.ko.md` | Input observation notification — live Qt reentry |
| `INPUT-PRECISION-CONTROL-TRANSACTIONS.ko.md` | 정밀 조절 입력과 설정 트랜잭션 |
| `INPUT-SCROLL-CONTACT-LEASES.ko.md` | 입력 경험 통합 VI — 스크롤 잠금의 접촉 소유권 |
| `INPUT-TABLET-AND-TOUCH-OWNERSHIP.ko.md` | 입력 경험 통합 III — 네이티브 펜과 물리 접촉 소유권 |
| `INSTALLED-SESSION-DAEMON.ko.md` | 설치된 세션의 데몬 경로 일관성 |
| `INSTALLER-CONFIG-NO-REPLACE.ko.md` | 시작 compositor 설정의 원자적 no-replace 게시 |
| `INSTALLER-UNINSTALL-RECOVERY.ko.md` | 컴포지터 설치 제거의 대상 권한과 복구 보존 |
| `INTEL-PERF-BINDING.ko.md` | Intel PMU syscall binding reuse |
| `KINETIC-DRIVER-DIRECT-RUNNING.ko.md` | KineticDriver의 동기 runningChanged 재진입 |
| `KINETIC-KNOT-REUSE.ko.md` | Legacy kinetic curve — Hermite knot 재사용 |
| `KINETIC-NOTIFICATION.ko.md` | Kinetic notification — Qt binding reentry |
| `LIST-SYNC-MIXED-INSERTIONS.ko.md` | Mixed insertion/reorder planner |
| `LIVE-REDUCED-MOTION.ko.md` | 실행 중 Reduce Motion 설정 전환 |
| `MALLOW-ADAPTIVE-PANE.ko.md` | Adaptive Pane — 폭·방향·편집 상태 보존 |
| `MALLOW-DIALOG-VIEWPORT.ko.md` | Confirmation Viewport — 길어진 확인 내용과 고정 액션 |
| `MEDIA-PICKER-SESSION.ko.md` | Media Picker — 살아 있는 재생기와 선택 세션 |
| `MOTION-FIXED-SCHEMA-NORMALIZE.ko.md` | 모션 override 정규화의 고정 스키마 경로 |
| `MOTION-SINGLE-RESOLUTION.ko.md` | Synchronous motion resolution: stable inputs and authored curves |
| `MULTI-OUTPUT-ACTIVATION-AUTHORITY.ko.md` | 다중 출력 활성화 권한 일관성 |
| `NAVIGATION-UNICODE-CONTRACT.ko.md` | 탐색 Unicode 입력 계약 통합 |
| `NETWORK-OBSERVATION-BOUNDARY.ko.md` | Network Observation — 주소와 진단의 표현 경계 |
| `NIGHT-LIGHT-CONTROL-OWNERSHIP.ko.md` | Night Light control completion ownership |
| `NIGHT-LIGHT-SOLAR-BOUNDARIES.ko.md` | 야간 모드: 극지방 및 시간대 독립적인 일출·일몰 전환 |
| `NOTIFICATION-BATCH-EXPIRY.ko.md` | Notification Batch Expiry |
| `NOTIFICATION-DELIVERY-APPROVAL.ko.md` | 알림 승인 대상의 유일성 및 재진입 경계 |
| `NOTIFICATION-PRUNE-DELIVERY-BOUNDARY.ko.md` | Notification history pruning and delivery ownership |
| `NOTIFICATION-REPLACEMENT-BATCH.ko.md` | 알림 교체의 일관된 delivery 관측 |
| `PAIRED-EVIDENCE-RECOVERY.ko.md` | Paired evidence recovery — actual Qt visual tree |
| `PALETTE-SELECTION-TRANSACTION.ko.md` | Palette Selection — 정확한 추천 색 선택과 저장 |
| `PLANNING-BACKUP-FLAT-RECORD.ko.md` | 일정 백업 JSONL 레코드의 구조적 파싱 상한 |
| `PLANNING-STORAGE-GENERATION.ko.md` | 일정·할 일 SQLite 저장소 세대 보존 |
| `PLASMA-CAPABILITY-PARALLEL.ko.md` | Plasma capability 병렬 조회 |
| `POINTER-CONFINEMENT-CONVEX-INTERIOR.ko.md` | 포인터 confinement의 convex interior 경로 |
| `POINTER-LEASE-PUBLICATION.ko.md` | PointerPull 소유권 게시 중 재진입의 직렬화 |
| `POINTER-OUTPUT-INTERIOR-ROUTING.ko.md` | 포인터 일반 이동의 출력 경로 할당 제거 |
| `POLICY-SAVE-INTENT.ko.md` | Policy Stamp — 자동 잠금·자동 전원 설정의 승인 |
| `POPUP-READING-BURST.ko.md` | Popup reading continuity across delivery bursts |
| `PORE-MATERIAL-COEFFICIENTS.ko.md` | 미세 기공의 고정 material-space 계수 재사용 |
| `PRESS-SURFACE-BOUNDARY.ko.md` | Press Boundary — 공유 버튼 표면의 생명주기 |
| `QML-FIXTURE-CONTRACT-RECOVERY.ko.md` | Qt 회귀 테스트 fixture의 현재 런타임 계약 복원 |
| `QMP-ELAPSED-FRAMING.ko.md` | QMP 송수신 elapsed deadline과 선형 프레이밍 |
| `RECENT-OPEN-OWNERSHIP.ko.md` | Recent Open Ownership |
| `RECENT-PROVIDER-PUBLICATION.ko.md` | 최근 파일 권한 관측의 게시 경계 |
| `ROLE-OPTICS-EVIDENCE.ko.md` | 부위별 광학 렌더 증거 |
| `SAVED-WIFI-ACTIVATION-SIGNAL.ko.md` | Saved Wi-Fi activation event hint |
| `SCOPED-SEARCH-PLAN.ko.md` | 범위 파일 검색의 실제 순회 비용 감소 |
| `SECONDARY-FRAME-RECOVERY.ko.md` | 다중 출력 프레임 복구 및 주사율 계약 |
| `SEMANTIC-SELECTION-CONTROLS.ko.md` | 공통 키보드·컨트롤러 선택 계약 |
| `SESSION-DIAGNOSTICS-BOUNDED-QUERY.ko.md` | 세션 진단의 D-Bus 응답 경계 |
| `SESSION-PIDFD-REGISTRATION-FALLBACK.ko.md` | Session supervisor: recover from pidfd registration failure |
| `SETTINGS-SAFE-OWN-COPY.ko.md` | 설정 스냅샷 복제 비용 감소 |
| `SETTINGS-SNAPSHOT-PINNED-READ.ko.md` | 설정 스냅샷의 inode 선검증 |
| `SETTINGS-WRITE-HANDOFF.ko.md` | Settings Write Handoff |
| `SHELL-BUS-IPC-BOUNDS.ko.md` | 셸 D-Bus IPC 과부하 및 장애 복구 |
| `SHELL-IPC-PIDFD.ko.md` | 셸 IPC 자식 종료의 이벤트 기반 대기 |
| `SHELL-OUTPUT-IDENTITY-BEFORE-GEOMETRY.ko.md` | 화면 식별과 기하 관측의 분리 |
| `SPARSE-KERNEL-COPY.ko.md` | Large sparse extent kernel transfer |
| `SPECTRUM-NATIVE-MONITOR-POLICY.ko.md` | 오디오 스펙트럼의 네이티브 모니터 정책 |
| `STACK-RECONCILIATION-20261208.ko.md` | 창 관리 임계 경로 — 최소 z-order 재조정 (2026-12-08) |
| `START-BUNDLE-COVERAGE-20261210.ko.md` | 설치 파일 검증 누락 복구 |
| `START-GUARD-PIDFD.ko.md` | 시작 보호 프로세스의 SIGCHLD 차단 환경 pidfd |
| `START-GUARD-STATE-PUBLICATION.ko.md` | 세션 시작 보호 기록의 inode 기반 게시 경계 |
| `STATE-MARKS-CADENCE.ko.md` | State Marks cadence diagnosis |
| `STATUS-CHIP-SEMANTIC-CLOCK.ko.md` | Sugar Beads — 저장 상태와 장식 clock |
| `SUPER-TAP-OWNERSHIP.ko.md` | Super Tap Ownership — 단독 Super 입력의 실행 승인 |
| `SYSTEM-SETTING-INTENT.ko.md` | Sugar Intent — 시스템 설정의 관측과 승인 |
| `THEME-PREVIEW-POLICY.ko.md` | Theme Preview — 접근성·재질 미리보기의 일치 |
| `TIMER-TRANSITION-OWNERSHIP.ko.md` | Timer transition ownership |
| `TOAST-READING-ANCHOR.ko.md` | Toast Reading Anchor |
| `TOUCH-OWNERSHIP-NOTIFICATION.ko.md` | Touch ownership notification — live QML reentry |
| `TOUCH-SLOT-COLLISION-BOUND.ko.md` | 물리 터치 슬롯 충돌 탐색의 복잡도 제한 |
| `UNKNOWN-AUDIO-GAIN.ko.md` | 오디오 측정값과 장치 권한 분리 |
| `WEATHER-OBSERVATION-SURFACE.ko.md` | Weather Observation — 관측과 상태 표현 |
| `WIDGET-TRUTHFUL-PROGRESS.ko.md` | Sugar Progress — 실제 상태를 표현하는 위젯 |

---

## `ADJUST-KEY-OWNERSHIP` — AdjustRow — 키 release가 포인터 트랜잭션을 종료하지 않도록 입력 소유권 분리

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 실제 [Qt 실패](https://github.com/choru06/Marshmallow/actions/runs/48297535075/job/148280802880): 누른 채 오른쪽/Shift+왼쪽 입력 후 preview 1.75→1.6. [QQuickSlider 소스](https://codebrowser.dev/qt6/qtdeclarative/src/quicktemplates/qquickslider.cpp.html)에서 네이티브 keyReleaseEvent가 모든 키에 pressed=false를 적용하고 Left/Right가 modifier와 무관하게 값을 변경하는 사실을 확인했다.

AdjustRow가 직접 처리하는 키는 release까지 소유한다. 포인터가 활성/종료 대기/취소된 상태에서는 어떤 key release도 native pressed writer에 전달하지 않는다. 유효하지 않은 modifier의 Left/Right도 네이티브 fallback에서 차단한다. 무관한 키 press와 idle release는 보존하며 실제 Shortcut routing은 앞서 처리된다. 기존 저장/취소/범위/geometry/feedback 유지, 추가 노드/타이머 없음.

생산 QML 함수 추출 및 native fallback 모델 V8 0/2→2/2, 69 assertions. 실제 Qt 기존 회귀에 12개 키/수정키 조합 및 idle 경계를 추가. Qt/CI 재실행 필요.

## `BUTTON-AVAILABILITY-CONTRAST` — 고대비 비활성 버튼 — 가독성과 조작 가능 상태의 분리

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. TouchButton의 기존 opacity 0.48은 고대비 사용자가 선택한 명도 보정을 다시 약화시키며, 설정 전환 중 기존 Behavior의 writer가 남을 수 있다. 디자인 기준은 본문/상태 4.5:1이며, 비활성 버튼도 이유와 이름을 읽을 수 있어야 한다.

일반 모드의 fade는 기존 recipe를 재사용하되 opacity의 독립된 amount로 관리한다. 고대비에서는 즉시 opacity 1, 강조 행동의 fill 대신 카드 색/얇은 outline, elevation 제거. accent selection은 유지한다. 고대비/숨김/설정 전환에서는 실제 root animation writer를 stop하고 목표에 정착한다. 외부 opacity binding, 48px hit target, 버튼의 disabled 의미, 기존 Accessible.description은 유지한다. 새 clock/paint node 없음(Behavior 교체).

검증: 생산 QML 함수 및 binding을 추출해 V8에서 기준 0/3 → 후보 3/3, 41 assertions. 실제 Qt fixture에서 고대비 전환, light/dark 네 팔레트 label 대비, 비활성 outline, 활성화/비활성 fade 취소를 검증하는 회귀 추가. 실제 Qt 및 화면 캡처는 대기 중.

## `CAPABILITY-PROBE-OWNERSHIP` — Capability discovery terminal ownership

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. BridgeProcess.complete는 active=false를 게시한 뒤 completionGate를 해제하고 finished를 emit한다. CapabilityMonitor가 request.running만 추적하면 runningChanged observer의 refresh가 이 gap에서 start(false)를 받아 실제 이전 성공을 synthetic failure로 대체하거나 retry를 중복 예약할 수 있다. 논리 probePending + non-notifying phase gate로 launch/terminal을 보유하고, state/timer/pending의 동기 observer refresh는 한 번의 후속 probe로 합친다. 기존 standalone 권한 폐기, Plasma capability union, backoff 및 완료 시 자동 중지 유지.

실제 QML 함수의 V8 fixture: base 1 pass/4 fail → candidate 5 pass/0 fail, 27 assertions. 기존 start recovery test 1/1 통과. 실제 Qt signal fixture 추가(미실행). Draft, Qt integration/실기기 미검증.

## `COLLISION-PLAN-DEFER` — Collision spring — discarded curve elimination

기준 `ea85ec5a15775cec6fbdb750ffbe4d824bf0d967`. `boundedKineticPlan`에서 충돌이 활성화될 때 기존 `kineticPlan`은 duration만 사용되고 24-segment curve 전체가 버려진다. 특히 nonlinear RK4 및 8-entry cache lookup/eviction이 낭비된다. 충돌 eligibility와 duration을 먼저 평가하고 fallback인 경우에만 일반 curve를 구성한다. 실제 충돌 768 integration steps, 96 segments, tangent/rounding/return contract는 변경하지 않는다. NaN/undefined endpoint와 overflowing wall span을 일반 계획의 기존 정규화 경로로 우회한다. 비수치 wall은 기존처럼 fallback. 외부 코드/의존성 없음.

#### 검증
격리 V8에서 finite seeded 5,000 plans, 10 경계/fallback 사례의 exact deep comparison. invalid endpoint 12개 및 overflow wall span에서 일반 계획과 동일. RED 2 fail → GREEN 3/3. 기존 motion-only HIG 7/7. 충돌 eligibility에서 nonlinear cache get/put 0회, 일반 fallback에서 각각 1회 확인. 실제 Node API 대신 대역 사용; Qt CI 미실행.

2,048 calls/표본, 5 paired AB/BA, warmup 1, Date.now ms, checksum 동일.
| workload | 기존 p50 | 개선 p50 |
|---|---:|---:|
| nonlinear collision | 440 | 389 |
| linear collision | 441 | 394 |
| no collision | 41 | 41 |

raw: nonlinear (441,383),(452,382),(440,398),(438,389),(429,391); linear (441,432),(448,379),(483,394),(429,396),(432,384); fallback (43,44),(40,41),(41,41),(41,40),(41,41). 벤치마크는 후보의 숫자 span guard 추가 전(동일한 finite 입력) 측정. 실제 GUI/FPS 아님.

```sh
git show ea85ec5a15775cec6fbdb750ffbe4d824bf0d967:companion-shell/motion.js >/tmp/motion-old.js
node --test tests/test_collision_plan.js tests/test_hig_motion.js
node tests/benchmark_collision_plan.js /tmp/motion-old.js
```

#### 최종 게시 코드 재측정

위 측정 후 비수치 wall guard까지 포함한 실제 게시 commit `b39ce2084ecf8a43fc1ef6c6270aff2b64f4d44f`에서 동일한 benchmark script를 다시 실행했다. p50 nonlinear 428→387ms (1.11×), linear 449→386ms (1.16×), fallback 42→41ms. Raw: nonlinear (423,387),(435,390),(431,389),(428,380),(425,379); linear (444,408),(459,386),(449,393),(444,372),(456,384); fallback (40,41),(44,40),(42,42),(42,41),(41,40). Checksum 동일.

## `COLOR-PREVIEW-PRECISION` — Color Precision — 실제 색상과 판정의 분리

수학적 sRGB 합성값은 소수 채널이고 미리보기/복사 HEX는 8비트로 반올림한다. 예: 검정/흰색 41.62%는 수학상 큰 글자 AA를 충족하지만 실제 #959595 swatch는 미달한다. 기존 수학적 결과/복사 계약을 보존하고 8비트 미리보기 대비와 판정을 별도로 표시한다. 일반/큰 글자 및 원본/합성/배경 swatch의 실제 색상을 일치시킨다. 관련 IME 조합 중/숨김/비활성 복사 및 추천 적용 차단. 원본 복사는 배경/불투명도와 독립적이다.

실제 ToolMath/ColorPreview 함수 및 동일 신규 테스트 본문 실행 120127개 단언 통과. Qt 회귀 추가, 실제 Qt/Wayland 화면 미검증.

## `CONFIRMATION-BOUNDARY` — Confirmation Boundary — 공통 인라인 확인/펼침

보이지 않거나 비활성화된 확인 영역의 미확정 destructive action을 취소하고, 재표시할 때 이전 질문을 되살리지 않는다. ask 중복은 epoch나 deadline을 변경하지 않으며 누른 시점과 현재 epoch가 다르면 click을 거부한다. 취소·확인 버튼은 실제 텍스트 폭에 따라 가로/세로 reflow하며 동일 객체와 포커스를 유지한다. 일반 펼침 영역은 논리 open을 보존하고 숨김에서 모션만 정착한다. RTL chevron과 접근성 제외 정책 일치. 기존 HIG QML 테스트에 숨김/비활성/좁은 화면/콘텐츠 유지 회귀 3건 추가. Qt 런타임 미실행.

## `DISPLAY-IDENTIFY-PUBLICATION` — 화면 식별 요청의 원자적 게시

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 DisplayIdentifyState.begin은 5개 QML property를 순차 게시하며 topology/allowed 변경 signal은 owner가 비어 있으면 무시했습니다. 중간 topology replacement 또는 cancellation이 발생하면 새/이전 화면의 snapshot 일부가 혼합되거나 늦은 cancel이 새 timer를 정리할 수 있습니다. #1548은 display geometry/duplicate 검증으로 별도 계층입니다.

단일 request object에 screen identity, rows, topology key 및 screen snapshot을 담아 게시, derived owner/active로 기존 외부 API 유지. non-notifying gate로 publication/cancel 중 reentry 차단, 관측된 topology loss는 A→B→A도 영구 폐기. timer restart 뒤에도 재검사. 실제 화면 구성을 변경하지 않으며 기존 5초 및 순서 무관 enumeration 유지. [Qt signals](https://doc.qt.io/qt-6/signalsandslots.html).

V8 실제 생산 함수와 기존/신규 regression 4개/34 assertions 통과. 실제 Qt synchronous signal regression 추가(미실행). Wayland 출력 제거/복원 및 live UI 미검증.

## `DOCK-WINDOW-SCAN-AND-CPU-SAMPLING-20261208` — 창 탐색 및 컴포지터 CPU 측정 신뢰도 (2026-12-08)

#### 선정과 기존 작업
- 기준 main: `107b22b27edbfdd2148f65e78e91bd4d0d52ebfa`. 기존 #787 스마트 배치, #858 앱별 창 관리, #840 작업 공간 탐색, #861 명령 팔레트, #797 창 전환 시각화와 겹치지 않도록 기존 셸 정책을 유지한다.
- #401은 실제 scene callback 정합성, #535/#542는 다중 출력과 dirty-driven frame pacing을 이미 제안한다. 본 PR에서 별도 프레임 스케줄러를 만들지 않는다.
- 현재 compositor는 nested GLES/headless Pixman 중심이다. DRM/VRR, 물리 멀티 GPU, 실제 input-to-photon 검증을 이 PR의 성과로 주장하지 않는다.

#### 설계 참고 (공개 명세/문서, 코드 복제 없음)
- [Windows DWM/DirectComposition](https://learn.microsoft.com/en-us/windows/win32/directcomp/architecture-and-components): 합성 엔진과 앱 업데이트의 분리. 범용 앱 호환성을 유지하되 불필요한 UI 탐색 비용을 제거한다.
- [Apple Core Animation](https://developer.apple.com/library/archive/documentation/Cocoa/Conceptual/CoreAnimation_guide/CoreAnimationBasics/CoreAnimationBasics.html): model/presentation/render 상태 분리. 기존 선택 모델과 시각 표현을 유지한다.
- [iPadOS 멀티태스킹](https://developer.apple.com/design/human-interface-guidelines/multitasking): 터치/키보드/포인터 선택의 일관성. 앱 바 동작 정책을 변경하지 않는다.
- [Android frame pacing](https://source.android.com/docs/core/graphics/frame-pacing): 일정한 표시 cadence와 측정의 중요성.
- [GNOME Mutter](https://blogs.gnome.org/shell-dev/2023/03/30/ensuring-steady-frame-rates-with-gpu-intensive-clients/): GPU 부하와 합성 deadline을 분리하여 평가한다.
- [KWin API](https://develop.kde.org/docs/plasma/kwin/api/): 사용자 정의와 명시적 창/작업 공간 상태. Plasma 전용 기능은 추가하지 않는다.
- [COSMIC](https://system76.com/cosmic): Rust 기반 통합 데스크톱, 일관된 셸. 기존 Smithay/Quickshell 구조를 유지한다.
- [Hyprland](https://wiki.hypr.land/0.57.0/configuring/core/config-options/): damage tracking, VRR 및 frame scheduling은 서로 다른 정책이다.
- [Niri redraw loop](https://github.com/niri-wm/niri/wiki/Development:-Redraw-Loop): 출력별 scheduling과 idle/damage 구분. #542와 중복하지 않는다.
- [Wayland core](https://wayland.app/protocols/wayland) / [presentation-time](https://wayland.app/protocols/presentation-time): frame callback과 실제 presentation은 동일하지 않다.

#### 변경
독립 셸은 앱 ID를 한 번만 읽어 전체/로컬 첫 창 및 활성 창의 후속 창을 찾는다. 앱별 count, 순환/랩어라운드, 로컬 우선, 활성 단일 창 최소화 capability, 반환 객체 정체성을 보존한다. 별도 배열, 타이머, IPC, 외부 의존성 없음.
CPU benchmark는 각 PID의 stat 읽기 직후 monotonic timestamp를 기록하고 해당 PID의 실제 간격으로 CPU 사용률을 계산한다. 전체 elapsedSeconds와 schema 1 및 기존 필드를 유지하고 각 row에 cpuIntervalSeconds를 추가한다. totalCpuPercent는 서로 다른 인접 측정 구간의 평균 합이며 동시 스냅샷은 아니다. PSS 순차 I/O 및 PID 재사용 검사는 유지한다.

#### 검증 기록
- Node v22.16.0, 로컬에서 main의 두 함수와 변경 함수의 동일 조건 추출 실행: 4096개 창의 appId 접근 8192→4096 (RED 실패, GREEN 통과), 5000개 결정적 입력 × 16 앱/출력 조합의 선택/액션/객체 일치.
- 같은 데이터와 9회 교차 측정 중앙값(마이크로초/호출): 64개 0.791→0.442, 256개 3.092→1.738, 1024개 12.937→6.759, 4096개 48.111→26.501. 추출 함수의 Node microbenchmark이지 QML/UI 지연이나 GPU 성능이 아니다. 기기/엔진/부하에 따라 달라진다.
- Python: 비대칭 샘플링 및 timestamp 순서 RED 2 실패 → GREEN 2 통과. 실제 /proc bash 프로세스 1초 smoke (CPU interval 1.001683s, 전체 1.003s) 성공. 이 smoke는 컴포지터 프로세스 측정이 아니다.
- 재현: `git show 107b22b27edbfdd2148f65e78e91bd4d0d52ebfa:companion-shell/standalone/StandaloneLogic.js > /tmp/mm-baseline.js`, `node tests/benchmark_dock_window_scan.js /tmp/mm-baseline.js`, `node --test tests/test_dock_window_scan.js tests/test_standalone_logic.js`, `python3 -B tests/test_compositor_benchmark.py`.
- 전체 Qt Quick/Wayland, Rust, 실기기 GPU, 프레임 latency, 실제 경쟁 OS 동일 조건은 미검증. 로컬 clone DNS 실패 및 Rust/Qt runner 부재. CI 결과 및 실제 세션 검증 전 Draft. Wayland wire protocol 변경 없음.

#### 통합 검증
위 수치는 원본 PR의 비교입니다. 현재 main에는 Dock 단일 탐색과 PID별 샘플 간격 계산이 적용돼 있습니다. 현재 측정기는 첫 stat 읽기 전후의 중간 시각을 sampledAtNs에 저장하고 cpuElapsedSeconds로 PID별 CPU 사용률을 계산합니다. 현재 main과 원본 PR의 Dock 처리 시간은 재검증에서 비슷했습니다. 다른 출력에서 선택한 활성 창은 현재 Dock 정책에 따라 최소화하지 않습니다.

## `EMPTY-STATE-FIXED-INPUT` — Empty Landing — 움직이는 안내와 고정 액션

활성 body/empty tree를 통째로 scale/translate하지 않는다. 실제 입력 평면은 고정하고 마스코트·설명 텍스트만 기존 entry/effects clock의 pose를 소비한다. 독립 empty 카드도 같은 계산을 사용하고 행동 버튼은 등장 프레임부터 표시한다. 작은 viewport에서는 전체 메시지와 액션이 스크롤 가능, 큰 viewport에서는 중앙 정렬. 두 tree는 보존하되 숨겨진 쪽은 접근성/입력에서 제외. 숨김·최소화·비활성에서는 기존 clock을 정착한다. 사용자 정의 empty 콘텐츠에는 별도의 이동 효과를 강제하지 않는다. JS 신규 테스트 36174개 단언 통과, Qt 입력·스크롤·숨김 회귀 추가. Qt/Wayland 실측 미완료.

## `FOCUS-CLIP-CONTAINMENT` — 포커스 수평 clipping 최적화 (Wave 7 재통합)

기준: `da4bce187ead90236a5bd12cf4e152bbd63aafb8`. #1619와 중복되는 ancestor 사각형 최적화는 제외하고, 마지막 수평 viewport clipping에서 완전 포함된 다각형의 두 임시 배열 및 교차 계산을 생략합니다. Y 범위는 순회로 산출합니다. Wave 7의 localRect/caret 처리와 ancestor clipping은 유지합니다.

실제 production JS V8 실행: 8 tests / 98391 assertions, 독립 baseline 비교 42000개 일치. 50,000 calls/sample, warmup 3회, AB/BA 15쌍, Date.now ms. P50/P95:

- direct: 132→88 / 141→105
- contained: 717→660 / 743→688
- mixed: 325→321 / 361→328
- caret: 497→494 / 537→530

재현: `node tests/test_focus_geometry.js`, `node tests/benchmark_focus_geometry.js da4bce187ead90236a5bd12cf4e152bbd63aafb8`. 실제 Qt/GPU/FPS 측정은 아님. 최신 main을 merge parent로 포함하여 충돌 해소. 기존 PR의 ancestor 실험 결과는 이전 커밋 기록에 보존.

## `FOCUS-CONTINUITY` — Focus Continuity

공통 FocusScrollView와 ToolPage의 서로 다른 포커스 reveal 수식을 공유 기하로 통합. 변환 및 중첩 clip을 고려하며 큰 편집기는 새 포커스에서만 상단 정렬, layout 변경에는 이미 보이는 부분을 보존. 수동 스크롤 중 포커스 복원 금지와 기존 입력 lock 유지, 콘텐츠 축소 후 clamp. 소유 Timer로 지연 콜백 수명 관리. JS 실제 소스 테스트 40002개 단언 통과. 기존 QML 회귀 추가; Qt/Wayland 런타임 미검증.

자체 리뷰: 다른 창의 포커스는 좌표 변환 호출 전에 조상 확인으로 제외하고 해당 regression을 추가했다. QML 초기화 중 Timer 참조도 방어했다.

## `FOCUS-READING-BOUNDS` — Shared reading bounds for keyboard focus

기준 `ea85ec5a15775cec6fbdb750ffbe4d824bf0d967`. FocusScrollView는 편집 시 짧은 입력 필드도 caret만 표시해 테두리와 문맥을 잘라낼 수 있고 ToolPage는 가로 viewport를 검사하지 않아 좌우로 완전히 벗어난 컨트롤에도 세로 스크롤이 이동할 수 있다. 두 컨테이너에 공통 readingBounds를 적용하여 가로 clipping, 전체 필드 우선, 큰 편집기만 caret, 실제 padding clamp를 일치시킨다. 키보드/IME/input owner/gesture lock 변경 없음. #1625의 lease 변경과 별도 책임이며 동일 파일 병합 시 확인 필요.

V8 원격 JS 본문 RED 1 → GREEN 8/8, 56413 assertions. Qt 실제 짧은 TextArea 재편집 및 ToolPage 가로 이탈/복귀 회귀 추가. Qt/전체 CI 미실행.

최신 main `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`의 ScrollContactLock lease 및 polygon/axis-aligned 최적화를 보존한 merge commit으로 충돌 해결. 최신 baseline/후보의 전체 focus JS 테스트 본문과 실제 fixture workload를 V8 실행: 8/9 → 9/9, 122221 assertions. 이전 main 대상 실제 Node 8/8은 유지 기록이며 최신 main 병합 후 Node 재검증은 별도 필요.

## `GPU-INVENTORY-ISOLATION` — 혼합 GPU 계측의 실패 및 장치 세대 격리

기준 8c1df618aee53ad01af8330087ff28e29db6db86. 기존 optional query 중 한 worker가 OSError/ValueError/RuntimeError를 발생시키면 read_gpus 전체가 실패하고 _resource_values는 모든 GPU inventory를 unavailable로 바꾼다. 또 Intel query는 자체적으로 내부 장치 수명을 검증하지만, inventory 최초 조회와 worker의 조회 사이에는 동일한 card 이름이 다른 장치를 가리킬 수 있다.

예상된 계측 오류만 해당 reader 단위에서 None으로 처리, 다른 장치의 실제 결과 및 기본 inventory 유지. Intel 최초 장치 경로/dev/inode/vendor/product/driver 관측을 기록하고 모든 선택 worker 종료 후 재검증한다. 불일치 시 optional 수치와 intelSampled를 공개하지 않는다. 기본 GPU inventory 조회 경로에는 추가 worker 및 Intel identity 조회 없음. GPU status ok는 inventory 성공이며 모든 선택 계측 성공을 의미하지 않는다. 재검증은 atomic snapshot이나 ABA 방지 보장이 아니며 기본 clock/AMD inventory 자체의 경합은 별도. 예외 종류가 다른 프로그래밍 오류는 전파한다.

Linux 컨테이너에서 실제 read_gpus 및 identity helper 추출본(FNV-1a UTF-16 기준 9935add3, 후보 da9a6e7d, helper 포함 78df89bb), 임시 sysfs 구조와 실제 symlink 교체/driver rebind, 실제 worker 동기화 및 reader 오류 주입. 5 tests: baseline 2 failures + 10 errors (9 혼합 예외, 1 single, 2 교체), candidate 5/5 통과. 정상 혼합 결과 baseline/candidate 동일. 실제 GPU ioctl, Qt 및 전체 저장소 CI는 미검증. 성능 향상 수치 주장 없음. Intel 선택 계측에만 추가 stat/metadata 읽기; 장치 cap(4) 유지.
기존 failure propagation 기대값은 명시적 부분 성공 계약으로 수정했다. #1369는 ProcessResourceSampler 시작 시점, #1297은 선택 프로세스별 계측; 같은 모듈 통합 후 회귀 테스트 필요.

```sh
python3 -B -m unittest apps.native.tests.test_process_gpu_inventory_isolation apps.native.tests.test_process_resources
```

## `ICON-CATALOGUE-ABSOLUTE-METADATA` — Shell original icon catalogue: skip unrelated desktop metadata

Base 89803b18d0a8aba6cf74be668e802a0a3b59988d. AppIcons.qml starts originals.py --bridge-catalogue on singleton completion and on catalog changes. original_icons enumerates desktop files to discover only absolute Icon=/path and file:/// references; theme icon names are already handled by the hicolor/pixmap scanner. Prior icon optimizations focus on directory candidates and stat reuse, not desktop metadata.

The scanner retains bounded regular-file reads, UTF-8 validation, localized keys, duplicate section semantics, symlinks, file URI validation and selection order. An absolute-only negative prefilter skips splitlines and per-line processing if neither a literal localized Icon[ marker nor possible direct absolute assignment appears. Escapes cannot create the required leading slash or file:/// prefix. False positives use the existing full parser; no false negative for the supported grammar. The parser also skips unrelated keys before partition and avoids regex substitution for escape-free values. No global cache or deferred work.

#### Evidence
CPython 3.13.5, production desktop_icon_names FNV-1a 93bb9ef6→c3cbf73b; 20,000 randomized desktop entry documents across 11 splitlines separators, Unicode whitespace, malformed/localized keys, escapes and repeated sections: full and filtered output parity. Real temporary files, 500 entries, 40 localized names and comments per entry, 5% absolute icons, actual bounded read_regular_text and parser, 101 alternating warm-cache pairs. p50/p95/p99 ms: baseline 27.81399/32.21122/40.77322, candidate 5.02669/6.71742/8.34868 (p50 5.53x). No disk cache drop, full catalogue, QML, IPC, image decode or shell readiness measurement. Added tests to existing suite; full CI pending. No end-to-end claim.

## `IME-COMMAND-FRAMING` — IME 명령 스트림: 프레임 경계와 과대 레코드 복구

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 read_input의 누적 8192바이트 검사 후 buffer.clear()는 긴 레코드의 남은 suffix를 새 JSON 명령처럼 해석할 수 있고, 같은 read에 들어온 정상 레코드도 버립니다. 실제 stdin은 부모 전용이며 외부 권한 확대 문제로 과장하지 않습니다. 후보 선택/페이지 이동은 이미 revision/owner를 검증하므로 이를 유지합니다.

LF 프레이밍의 레코드별 한도, overflow discard-until-LF, 다음 정상 레코드부터 복구. 4096-byte read와 8192-byte 레코드 한도 유지, recursion error도 malformed JSON으로 폐기. 기존 소유권 검증과 1회 consume 보존. 새 의존성/타이머 없음.

테스트: 6 길이 × 5 chunk 분할의 동일 프레이밍, 과대 레코드 suffix 및 정상 다음 레코드, CR/LF 경계. 로컬 실제 Python 검증 결과는 별도 기록. 실제 Fcitx/Wayland 입력기 미검증.

## `IME-OPT-IN-LIFECYCLE` — IME opt-in helper의 시작·종료 수명 계약

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. setEnabled는 requested/reset/message를 게시한 뒤 무조건 worker.running=true로 전환하므로 QML 동기 disable이 들어오면 취소된 helper가 실행될 수 있습니다. 종료 처리 중 새 enable이 끼어들거나 label 상태 게시 중 disable되면 이전 세션 데이터가 남을 수 있습니다. Quickshell [Process](https://quickshell.org/docs/v0.3.2/types/Quickshell.Io/Process/)의 signal은 running이 아니면 무시되므로 늦은 started에도 종료 신호를 다시 전달합니다.

non-notifying gate로 시작/종료 publication 직렬화, disable의 영구 폐기, launch timer를 process 요청 이전에 arm, status publication에서 lookupSession 재검증. 중지 후 1초 뒤 여전히 running이면 SIGKILL로 종료를 요청. 다른 세션이나 외부 IME를 종료하지 않으며 기존 opt-in과 revision/owner 계약 유지. #1716 Unicode 경계와 별도.

V8 production 함수 기존 0 pass / 4 fail, 수정 4 pass / 0 fail (65 assertions). Qt 회귀 3개 추가, 실제 Qt/DBus/Fcitx 미실행. 늦은 started fixture는 방어적 모델이며 실제 upstream 프로세스 타이밍 계측이 아닙니다.

추가 리뷰: 중지 deadline은 첫 요청이 소유, 반복 disable/started가 연장하지 않도록 보강. V8 5 tests/67 assertions. API 반환 차이를 제외한 별도 전후 비교: main의 requested=false/running=true 및 retired showStatus=true/revision=1을 재현; 후보는 running=false, status=false/revision=0. 이전의 4개 실패에는 신규 API/fixture 차이도 포함되어 있었으므로 4개 제품 결함 재현으로 해석하지 않습니다.

## `IME-PROTECTED-TEXT-BOUNDARIES` — IME 후보 및 입력기 표시 문자열의 UTF-16 절단 경계

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. QML 길이는 UTF-16 code unit이므로 기존 20/24/256 상한은 유지합니다. 기존 combining()은 zero-class spacing/enclosing marks, regional-indicator flags, emoji tag, Hangul L-L 등의 내부 경계를 놓쳤습니다. method_label regex의 24 codepoint 선절단도 후속 결합 문자 확인을 불가능하게 했습니다.

[Unicode UAX #29](https://unicode.org/reports/tr29/)의 Hangul 연결 및 RI parity 규칙을 적용하고 표준 라이브러리 category로 mark 계열 보호를 확장. ZWJ 기존 보수적 규칙, ZWNJ, halfwidth kana marks, emoji tags, CRLF 보호. RI는 연속 전체가 아닌 2개씩 짝을 보존. 정규식은 전체 label을 bounded에 넘깁니다. 새로운 의존성 없이 제한된 cutoff 근처만 검사. 전체 UAX #29 conformance(Indic conjunct, Prepend 등)는 주장하지 않습니다. 문자열 내용, 후보 index, revision/owner 계약 및 UTF-16 예산 보존.

회귀: 11개 대표 조합의 모든 내부 UTF-16 cutoff, 연속 국기, 실제 method label 선절단. 로컬 Python 결과는 후속 기록. 실제 Fcitx/Wayland/Qt 글꼴 렌더링 미검증.

## `INPUT-CLIENT-GESTURES-AND-CARET` — 입력 경험 통합 II — 실제 앱 제스처 전달과 읽기/편집 연속성

2026-12-09 · 선행 PR #1458 위에 쌓는 후속 변경. Linux/Wayland 독립 세션 우선. 기존 터치 타깃, HIG, 모션 및 포커스 정책 유지.

#### 발견과 설계

1. 기존 dispatcher는 touchpad의 swipe를 viewport 전용으로만 처리하고 pinch/hold를 무시했다. 예약되지 않은 swipe도 소실되었다. 실제 앱 확대·회전·스크롤 중단에 필요한 [Wayland pointer-gestures](https://wayland.app/protocols/pointer-gestures-unstable-v1) 이벤트를 Smithay 0.7.0의 [pointer handle](https://github.com/Smithay/smithay/blob/v0.7.0/src/input/pointer/mod.rs), [protocol state](https://github.com/Smithay/smithay/blob/v0.7.0/src/wayland/pointer_gestures.rs)로 전달한다. 3-finger viewport 예약이 성공하면 해당 스트림은 끝까지 compositor 소유. pinch의 scale은 절대 배율, rotation과 이동은 이전 이벤트 대비 값이다. hold는 [libinput](https://wayland.freedesktop.org/libinput/doc/latest/gestures.html)의 취소 가능한 의미 이벤트이며 클릭을 합성하지 않는다.
2. 한 seat에 한 gesture만 소유한다. device ID, gesture kind, WlSurface, 마지막 pointer enter serial을 기록. 다른 장치/종류의 이벤트, focus leave/reenter, grab, lock, overview, assist, touch contact, device removal 및 세션 중단을 분리한다. Smithay의 pointer leave 취소를 존중하고 새로운 client에 terminal event를 보내지 않는다. 정상 종료는 정확히 한 번. 입력의 비유한 값 및 wl_fixed 표현 범위를 벗어나는 샘플은 취소한다. 별도 권한, 전역 키 주입, 앱 변경이 없다.
3. Overview의 0.75+0.50 fractional wheel 잔량이 서로 다른 마우스/터치패드에서 하나의 이동이 되는 문제를 device owner에 묶어 해결한다. 제거한 장치의 잔량만 폐기. v120가 한 축에만 있는 backend의 나머지 연속 스크롤을 잃지 않도록 축마다 변환. 앱으로 가는 axis 값은 유한/유효 범위만 통과시킨다. 진단 영역은 angle과 pixel 값이 다를 때 pixel을 우선하여 정밀 터치패드의 실제 방향을 표시한다.
4. 수동 스크롤 후 같은 TextInput/TextEdit를 편집해도 화면 밖에 남는 문제와, 긴 editor의 상단으로 매번 이동하는 문제를 해결한다. 새 focus는 기존 visibleBounds, 명시적 편집은 변환/clip을 적용한 실제 cursorRectangle을 reveal한다. scroll ownership은 사용자가 다시 편집할 때만 되돌아오며, 프로그램이 text/caret만 변경하면 수동 스크롤을 덮어쓰지 않는다. [Qt TextEdit](https://doc.qt.io/qt-6/qml-qtquick-textedit.html)의 textEdited(Qt 6.9+)는 기존 Qt 6.10/6.12 프로젝트 범위 안이다.

#### 검증

- 커밋된 FocusGeometry.js/InputCheckLogic.js와 3개 JS 테스트 파일의 콜백 18개를 V8에서 최소 Node API 대역으로 실제 실행. 기존 clipping·focus reveal·고정 입력 점검 및 신규 caret clipping/precision 방향 회귀 통과. 전체 Node runner는 미실행.
- Rust: headless TestServer + 실제 Wayland client protocol 객체를 사용하는 pinch/swipe/hold begin/update/end, wrong-device, removal, focus change, focus reentry, invalid samples, host recovery 및 Overview fractional isolation 테스트 추가. Cargo 미설치로 실행하지 못함.
- Qt Quick: 같은 editor에서 수동 scroll 후 실제 keyClick으로 cursorRectangle이 다시 viewport에 들어오는 테스트 추가. Qt runtime 미설치로 미실행.
- clone DNS 실패; GitHub API의 고정 commit으로 작업. 전체 CI와 실기기 검증을 병합 전 요구. 기존 선행 PR을 먼저 검토/병합하고 이 브랜치의 base를 main으로 바꿀 것.

#### 다음 검증 게이트

실제 터치패드에서 앱의 pinch scale/rotation, hold-to-stop, 시스템 3-finger swipe 충돌, 여러 장치 교대, lock/unlock과 pointer capture를 확인한다. Krita/Blender/브라우저의 실제 적용 여부는 각 앱 및 toolkit의 protocol 지원에 의존한다. 실제 latency·gesture accuracy·접근성 합격 수치 없음. tablet-v2 및 controller 입력 어댑터는 이 PR의 범위가 아니다.

## `INPUT-CONTACT-DIAGNOSTICS` — 입력 경험 통합 V — Sugar Contact Check: 전달 이벤트별 독립 진단

2026-12-09 · Wave 5B 통합 main `16a4d8c5`에서 시작. #1512/#1533/#1570의 compositor/launcher 변경은 중복 구현하지 않는다. 이 변경은 기존 제어 센터의 InputCheckCard를 확장한다.

#### 발견 및 구현

1. 기존 진단은 MouseArea의 마우스 이벤트를 모두 클릭으로 기록하고, 직접 다중 터치의 접촉/이동/해제/동시 접촉을 검사할 수 없었다. Mouse/TouchPad 전용 TapHandler와 WheelHandler, mouseEnabled:false인 별도 MultiPointTouchArea, Stylus/Airbrush 전용 PointHandler/HoverHandler로 Qt가 전달한 이벤트 종류를 분리한다. 이는 **물리 장치의 신원을 인증하는 방법이 아니다**. 드라이버가 이미 마우스로 변환한 입력과 합성 테스트 이벤트는 Qt가 전달한 유형으로 보인다.
2. 터치 최대 10개를 표시한다. 새 down만 live slot을 열고 중복 down, orphan move/up, 비유한 좌표를 거부한다. 8 logical px 이상의 이동, 정상 up, 동시 2개 이상을 별도 확인한다. cancel은 up으로 기록하지 않는다. 영역 크기 변경/비활성화/포커스 상실/초기화에서 live contacts를 폐기한다. 전용 패드 내에서 drag threshold에 도달한 터치를 grab하되 패드 밖의 기존 페이지 스크롤은 유지한다. 최대 10개 제한은 하드웨어 접촉 최대치의 인증이 아니다.
3. 펜 hover/contact/유효한 pressure 값 수신을 고정된 세 항목으로 관찰하고 현재 입력만 표시한다. 0이나 1 등의 유효한 값 하나만으로 필압 센서/정밀도를 확인했다고 표시하지 않는다. 세션 generation에 묶어 reset 이전 접촉이나 hover를 재사용하지 않는다. 기울기, 팜 리젝션, 지연 측정은 이 UI에서 판정하지 않는다.
4. Enter/키패드 Enter, 좌우 Shift 등 여러 물리 키가 한 표시 타깃을 공유하면 기존 held 집합은 첫 release에서 타깃을 지웠다. nativeScanCode가 있는 경우 accepted held key의 volatile identity로 사용하고 없는 경우 Qt semantic key+keypad bit를 사용한다. 마지막 source가 해제될 때만 표시를 해제한다. release 당시 modifier/semantic key가 바뀌어도 press의 source로 처리한다. 키 그룹/포커스/세션을 벗어나면 volatile source를 버린다. Qt에서 구별할 수 없는 같은 scan code를 보내는 두 키보드나 native code가 없는 변환 입력은 독립 식별을 보장하지 않는다.
5. doubleTapped는 같은 generation에서 관찰한 두 탭만 확인한다. 포커스 상실 시 generation을 갱신해 이전 눌림과 release를 분리한다. 보고서는 고정 항목별 확인 개수와 최대 동시 접촉 개수만 복사한다. 좌표, scan code, device ID, 누른 키 순서, pressure 값은 내보내지 않고 파일·로그·네트워크에 저장하지 않는다. live 접촉 이동/held-state 변화가 아닌 보고서 자체가 바뀌는 경우에만 복사 완료 표시를 초기화한다.

#### 근거

[Qt MultiPointTouchArea](https://doc.qt.io/qt-6/qml-qtquick-multipointtoucharea.html), [TouchPoint](https://doc.qt.io/qt-6/qml-qtquick-touchpoint.html), [TapHandler](https://doc.qt.io/qt-6/qml-qtquick-taphandler.html), [WheelHandler](https://doc.qt.io/qt-6/qml-qtquick-wheelhandler.html), [KeyEvent](https://doc.qt.io/qt-6/qml-qtquick-keyevent.html), [QKeyEvent](https://doc.qt.io/qt-6/qkeyevent.html). Qt는 press/release/cancel을 별도로 전달하며 pointer handler의 device 필터를 제공한다. nativeScanCode는 제공되지 않을 때 0이다.

#### 검증

- 실제 Node v22.16.0: `node --test tests/test_input_contact_diagnostics.js` 신규 6개 통과, 실패 0. Git blob hash로 원격 커밋과 바이트 동일 확인: production JS `ca41d4938a6d54914a06a89550ecbc5154500ad3`, test `944d3e91304836d0c7b89fb5e4025cc8943714aa`.
- 커밋된 JS와 신규/기존 3개 테스트 파일 18개 콜백을 별도 V8 환경에서 최소 Node API 대역으로 실행, 실패 0. 실제 Node 전체 suite 실행과 구분한다.
- 합성 무작위 128×512=65,536 접촉 전이에서 독립 Set 기반 oracle과 contact ID 집합, peak, 정상 해제/동시 접촉/접촉 플래그 대조. 1,001개 유효 pressure 값, invalid/duplicate/orphan/reset, 동시 Enter key alias와 늦은 release 회귀 포함.
- Qt Quick 실제 이벤트 경로용 suite 4개 추가: touch/mouse 분리, 동시 2접촉 이동/해제, reset 중 접촉 격리, copy receipt 안정성. Qt Quick runtime 부재로 미실행. QTest의 합성 touch가 실제 digitizer를 입증하지 않는다.
- 로컬 clone DNS 제한으로 GitHub API의 고정 commit 기준 작업. CI와 Qt runtime 및 물리 장치 확인 전 draft 유지.

#### 병합 전 실기기 게이트

직접 터치스크린의 1~10개 접촉, 터치 취소/화면 회전/페이지 스크롤, 물리 마우스/터치패드/펜의 Qt 전달 유형, 펜 hover/tip/pressure, 더블클릭 및 reset 경계, 좌우 수정키/키패드 Enter, 잠금·창 비활성화에서 volatile 상태 정리를 검증한다. 입력 이벤트 수신 확인과 하드웨어 정상 판정은 구별한다. 게임패드 raw input 진단, 펜 기울기, 팜 리젝션, latency 측정 및 compositor의 별도 입력 PR 병합은 남아 있다.

#### 실제 Qt의 동기 키 상태 게시

Qt 6.12 CI에서 `heldKeySources` 계산 바인딩이 평가되는 동안 관찰자가 세션을 초기화하면 동일 바인딩의 재진입 경고가 발생하고 초기화된 표시가 덮어써졌다. 단일 keyState가 실제 소유권을 가지며 공개 observation과 sources는 읽기 전용 직접 alias로 게시한다. 각 신호 뒤 상태 identity를 다시 확인하여 이전 발행이 새 세션의 값을 덮지 않는다. 반복 이벤트는 같은 값을 재게시하지 않는다. 실제 생산 함수의 동기 notification 테스트와 두 공개 신호에서 세션을 초기화하는 Qt 회귀를 검증한다. 복사 요약에 scan code나 키 이벤트 이력을 포함하지 않는 기존 계약을 유지한다.

## `INPUT-CONTINUITY-II` — 입력 연속성 II — 정밀 스크롤, 포커스, 펜 진단 (2026-12-09)

기반: #1458의 물리 입력 수명주기 수정. 이 후속 변경은 이전 PR을 base로 하며 독립 세션 compositor와 기존 Qt 셸/Kit를 재사용한다.

#### 발견한 실제 결함과 해결

- Overview의 fractional remainder가 같은 discrete 분류의 다른 장치, source 또는 axis에서 재사용되면 의도하지 않은 한 단계 이동을 일으킬 수 있었다. device/source/axis/target을 경계로 remainder를 초기화하고 해당 장치 분리 때만 폐기한다.
- Wayland scroll frame에서 기존 코드는 backend가 제공한 physical relative direction을 잃고, 일부 wheel의 유효 v120이 amount=0일 때 사라졌다. source별 pixel/v120/explicit finger stop을 분리하고 비유한 값/범위 밖 wire 값을 차단하며 의미 없는 frame은 전달하지 않는다. client 스크롤 가속이나 natural scroll 방향을 다시 적용하지 않는다.
- ToolPage는 focus 자체와 content 크기만 관찰했다. FocusScrollView와 동일한 active focus ancestry 정책을 재사용하여 이동/크기/회전/scale/clip 변경 시 표시된 focus를 노출한다. 명시적으로 스크롤한 동안에는 geometry 변경에 의한 강제 복귀를 하지 않는다.
- ShortcutsWidget에서 Page Up/Down이 이제 현재 page slot을 유지하여 이동하고, 마지막 불완전 페이지에서는 가장 가까운 유효 slot으로 간다. 좌우 RTL 및 기존 방향 탐색은 유지한다.
- 셸 TouchButton 및 native Kit에서 Qt semantic Select를 Return/Enter와 같은 활성화 계약으로 처리하고 auto-repeat는 실행하지 않는다. 이것은 키 매핑 호환성 개선이며 물리 게임패드 드라이버나 권한이 필요한 adapter를 구현한 것은 아니다.
- 입력 점검 카드에 local stylus/airbrush 전용 hover/contact와 실시간 pressure 및 위치 표시를 추가했다. 테스트를 시작한 상태에서만 동작하며 결과 요약에 좌표, tool ID, pressure를 포함하지 않는다. 값 0은 필압 지원/고장을 판정하는 근거가 아니며 tilt/palm rejection은 이 UI로 판정하지 않는다.
- 입력 점검의 wheel 방향은 Qt pixel delta가 유효한 이동을 나타낼 때 해당 축에서 angle delta보다 우선한다.

#### 공개 기술 근거

[libinput scrolling](https://wayland.freedesktop.org/libinput/doc/latest/scrolling), [v120 wheel API](https://wayland.freedesktop.org/libinput/doc/latest/wheel-api.html), [Wayland wl_pointer](https://wayland.app/protocols/wayland), [Smithay 0.7 AxisFrame](https://smithay.github.io/smithay/smithay/input/pointer/struct.AxisFrame.html), [Qt PointHandler](https://doc.qt.io/qt-6/qml-qtquick-pointhandler.html), [Qt HoverHandler](https://doc.qt.io/qt-6/qml-qtquick-hoverhandler.html), [Qt handlerPoint](https://doc.qt.io/qt-6/qml-qtquick-handlerpoint.html).

#### 검증 및 제한

신규 JS 회귀 테스트 5개: 99,840개 페이지 이동/RTL 조합, focus ancestry, precision wheel, 1,001개 유효 필압 샘플 및 잘못된 값, 48개 의미 키/modifier/활성/repeat 조합. V8에서 실제 소스와 테스트 콜백 실행(최소 Node API 대역); 실제 Node runner 전체 실행이나 물리 입력 지연 측정은 아니다.

Rust axis payload 및 remainder isolation 테스트, Qt Quick ToolPage focus reveal 테스트 추가. 로컬 clone DNS 제한, Rust/Qt runtime 부재로 빌드/통합 실행 미완료. CI와 실기기 검증이 병합 전 필요하다. 펜 tablet-v2 compositor delivery, controller adapter, app-facing pinch/hold, per-device touch ownership은 여전히 별도 구현이 필요하다. 성능 개선율 및 세계 최고 수준의 UX를 실측으로 입증했다고 주장하지 않는다.

#### Wave 5B 통합 검증 (2026-12-09)

위 기록은 개별 PR 작성 당시의 상태다. 통합 기준 HEAD는 `33069428`이며, #1386의 merge-base는 `8c1df618`, 나머지 담당 PR의 merge-base는 `a71d92b0`이다. 각 기준부터 해당 원격 브랜치까지의 diff를 비교했다.

- #1471에 포함된 #1458을 중복 적용하지 않고, 장치 제거·host recovery·정밀 축 전달·잔여량 격리·포커스·펜 진단·의미 키 처리를 함께 유지했다.
- #1428의 시간 기반 EMA와 동일 timestamp 정지/반전 취소를 결합했다. 두 PR의 Rust 회귀를 모두 보존했다.
- #1441의 `overview_entries()` 단일 순회와 #1444의 대표 marker 후보 가지치기·빈 검색 비용 절감·최대 8개 페이지 정렬을 함께 적용했다. 숨김 창 수, 대표 창 fallback, 전체 정렬과 동일한 페이지 결과의 회귀를 보존했다.
- #1386 ToolPage 접촉 잠금과 #1471의 조상 geometry 관찰을 결합했다. #1470의 실제 수평 가용 영역 및 외부 포커스 제외, #1475의 마지막 접촉 해제 시 reset 우선 처리·수동 스크롤 취소·숨김 timer 정리를 유지했다. 포커스 변경 처리에서는 갱신 전 `focusPath` binding을 읽는 순서 의존을 피하도록 현재 포커스의 조상을 직접 확인한다.
- native-session이 호출하는 `on_pointer_button`을 `pub(crate)`로 수정했다. #1471의 사용되지 않는 `scroll_overview` 테스트용 래퍼는 제거했다. lint 억제와 MSRV 상향은 추가하지 않았다.

WSL `Marshmallow`, Qt 6.12.1 offscreen/software, 기존 Quickshell 대역으로 확인했다. 모든 Cargo 호출의 target은 stable `/mnt/d/_Dev/.marshmallow-cargo-target`, MSRV `/mnt/d/_Dev/.marshmallow-cargo-target-msrv`를 사용했다.

| 검사 | 결과 |
| --- | --- |
| compositor `cargo test --locked`, `RUSTFLAGS="-D warnings"` | 902 passed, 0 failed, 기존 ignored 17개 |
| native-session 바이너리 단위 검사, `-D warnings` | 853 passed, 0 failed, 기존 ignored 1개; 기본 검사와 중복되는 항목 포함 |
| stable `cargo build --locked --features native-session`, `-D warnings` | 성공, private-method 오류 없음 |
| Rust 1.80.1 기본 및 native-session `cargo build --locked`, `-D warnings` | 각각 성공 |
| 담당 Node 5개 파일 | 20 passed, 0 failed |
| Qt `focus_scroll` / `gestures` / `pointer_pull` / `tool_contact` | 34 / 34 / 11 / 6 passed, 0 failed, QML 경고 0건 |
| 합성 QTabletEvent로 실제 InputCheckCard 확인 | 호버→접촉→필압 70%→80%→해제 확인 |
| Python 3.9 grammar 검사 | 통과; Python 소스 수정 없음 |

공유 작업 트리 전체 Node 검사 시점에는 1,124 passed / 12 failed였다. 담당 밖 `test_app_lab_transport.js` 8개, `test_profile_launch_queue.js` 2개, `test_pairing_recovery.js` 1개, `test_timer_pause_clock.js` 1개 실패는 수정 권한 밖이므로 남겼다. CI coverage는 `tests/test_qml_visual_lookup.py`, `tests/test_sugar_evidence.py` workflow 등록 누락으로 1 passed / 1 failed였다. 본 작업의 새 JS 파일은 기존 `node --test tests/test_*.js`, 새 QML suite는 기존 자동 탐색으로 실행된다. `.github/workflows/*`와 Plasma mirror는 수정하지 않았다.

전체 QML 검사에서는 담당 밖 `SessionExtras::test_ime_opt_in_selection_and_stale_reply`의 `JSON.parse(worker.writes[0])`가 실패했다 (`tst_session_extras.qml:785`). 공유 작업의 `ImeState.send`에 추가된 네 번째 `expectedSession` 인자를 이 기존 테스트가 전달하지 않아 요청이 거부된다. 관련 테스트를 고칠 때는 현재 `ime.lookupSession`을 전달해야 하며, 제품의 세션 소유권 검사를 완화해서는 안 된다. 해당 파일은 이 작업의 수정 허용 범위 밖이다.

전체 QML 실행은 101 suite를 발견했고, 실제 실행 통과 98개 / 실패 2개 / 건너뜀 1개였다. 실행기의 `99 passed / 2 failed` 집계에는 Qt Virtual Keyboard 미설치로 건너뛴 `ime_composition` 1개가 포함된다. QML 경고는 0건이다. 두 실패는 위 `session_extras`와 담당 밖 `ThemeColorStudio::test_color_specimens_follow_live_text_scale_and_do_not_round_up` (`tst_theme_colors.qml:161`, 배율 변경 후 `minimumReadWidth` 증가 기대)다. 따라서 담당 검증과 별개로 공유 트리 전체 GREEN은 달성하지 못했다.

`theme_colors`는 같은 원본 테스트용 imports를 사용한 격리 비교에서도 후보와 HEAD의 `FocusScrollView.qml`·`FocusGeometry.js` 모두 같은 161행 기대에서 실패했다. 이번 포커스 통합의 회귀로 확인되지는 않았으며, 해당 테스트와 글자 측정 환경을 담당자가 조사해야 한다.

이 검증은 물리 펜/터치패드, DRM/VT 전환, 실기기 latency 측정을 대신하지 않는다.

##### 변경 파일

- 수정 19개: `apps/native/qml/Marshmallow/Kit/MallowKeys.js`; `companion-shell/`의 `FocusGeometry.js`, `FocusScrollView.qml`, `InputCheckCard.qml`, `InputCheckLogic.js`, `ShortcutsNavigation.js`, `ShortcutsWidget.qml`, `SwipeGesture.qml`, `ToolPage.qml`, `TouchButton.qml`, `gesture.js`; `compositor/src/`의 `desktop_catalog.rs`, `input.rs`, `input/touch_tests.rs`, `native_session.rs`, `overview.rs`, `wm/gesture.rs`; `tests/qml/tst_focus_scroll.qml`, `tests/test_focus_geometry.js`.
- 신규 11개: `docs/research/`의 `DESKTOP-CATALOG-PAGE-COST.ko.md`, `INPUT-CONTINUITY-II.ko.md`, `INPUT-LIFECYCLE-AND-MULTIMODAL-UX.ko.md`, `SUGAR-CONTACT.ko.md`, `SUGAR-SCROLL-RESET.ko.md`, `VIEWPORT-GESTURE-TIME-CONSISTENCY.ko.md`; `tests/qml/tst_tool_contact.qml`, `tests/test_focus_scroll_reset.js`, `tests/test_input_continuity.js`, `tests/test_input_velocity.js`, `tests/test_tool_contact.js`.

## `INPUT-CONTROLLER-NAVIGATION` — 입력 경험 통합 IV — 물리 게임패드 탐색과 의미 키의 단일 실행

2026-12-09 · Wave 5B 통합 main 16a4d8c5에서 시작. #1458은 해당 통합 커밋에 반영되어 종료되었고, #1512/#1533은 별도 검토 중이므로 중복 구현하지 않는다.

#### 네이티브 게임패드 (옵트인)

기존 독립 세션 실행 인자에 다음을 추가한다. /dev/input/eventN은 재사용될 수 있으므로 안정적인 udev by-id 또는 by-path의 *-event-joystick symlink만 허용한다.

```sh
# 기존 --native-output/--headless-gles 등 네이티브 실행 옵션 뒤에 추가
--controller-device /dev/input/by-id/usb-EXAMPLE-event-joystick
# 선택: 실제 장치의 ABS_X/ABS_Y 값 범위를 확인한 경우에만 추가
--controller-stick-range -32768:32767
```

기본값은 비활성화. 지정 장치가 joystick으로 분류되며 현재 seat에 속하는지 검사하고 libseat를 통해 읽기 전용 broker fd를 얻는다. 키보드로 분류된 장치는 거부한다. raw eventN, 일반 파일, 다른 seat, 변경된 open identity는 거부한다. EVIOCGRAB/uinput을 사용하지 않으며 임의 키 입력을 생성하지 않는다. 게임과 일반 앱의 evdev 이벤트는 그대로 전달된다. VT pause에서 controller source를 제거하고 opt-in resume에서 장치를 재검증한다. 분리/동기화 오류 발생 시 해당 adapter만 비활성화하고 compositor는 계속 동작한다. 안정적인 symlink로 다시 실행하거나 VT resume에서 재연결할 수 있다.

| 입력 | Overview 동작 |
| --- | --- |
| Guide (BTN_MODE) | 열기/이미 열린 Overview 소유권 얻기/취소 |
| D-pad (버튼 또는 HAT0) | 물리 방향 이동 |
| 왼쪽 stick (옵션 범위 지정 시) | 물리 방향 이동 |
| South (A 또는 Cross 위치) | 선택 확정 |
| East (B 또는 Circle 위치) | 취소 |
| L1/R1 | 이전/다음 페이지 |

Guide를 보내지 않는 장치는 이번 adapter에서 열 수 없다. 이는 게임에서 Start/A/D-pad를 사용할 때 시스템이 임의로 개입하지 않도록 명시적 입구를 택한 것이다. 마우스/키보드/터치의 의도적 입력, 창 목록 변경, Overview 닫기/재열기에서 소유권 generation을 폐기한다. 기존 lock/grab/shortcut inhibitor/레이어 포커스/터치/viewport swipe 경계를 통과하지 않는다. 일반 앱에서 D-pad/A/B를 키보드로 변환하지 않는다.

SYN_REPORT마다 단 하나의 의미 명령. HAT와 BTN_DPAD 신호는 OR, 반대 방향은 상쇄, 대각선은 기존 방향 유지. 보정된 stick은 0.60 진입 / 0.35 이탈 / 0.15 대각선 전환 차이로 떨림을 억제. 범위는 사용자가 확인한 두 축의 공통 최솟값/최댓값만 허용한다. 압력이나 장치별 자동 calibration을 추정하지 않는다. 첫 방향 반복 350ms, 다음 100ms; 지연 시 catch-up 없음. 불완전 frame은 반복을 일시 중지한다. 한 poll에서 하나의 action만 실행하고 250ms 이상의 poll 지연은 소유권과 대기 입력을 폐기한다. SYN_DROPPED를 포함한 배치는 전체를 거부하고 resync ioctl 없이 재개하지 않는다. 입력 읽기는 opt-in 시 16ms timer, 256개 record 제한으로 차단한다. 이는 물리 측정 지연 수치가 아니다.

#### 셸 키보드/의미 키

공통 SemanticKeys.js에서 Return, keypad Enter, Select의 일반 modifier/활성화/auto-repeat/release 계약을 정의한다. 기존 TouchButton 정책을 그대로 추출하며 launcher 결과 행, 계산 결과, 최근 앱, app tile까지 동일한 계약을 적용한다. Search TextInput의 첫 Enter와 IME composition은 native Qt에 맡기고 반복 Enter는 소비한다. Select는 조합 중이 아닐 때만 실행한다. 검색 범위 popup은 같은 키의 fresh press/release가 모두 있을 때만 열며 포커스/활성/표시 상태가 바뀌면 arm을 폐기한다. NativeSwitcher의 Select를 추가하고 반복 confirm/cancel을 금지한다. 방향 repeat와 Space 기본 동작은 유지한다.

#### 근거 및 검증

- [Linux Gamepad Specification](https://kernel.org/doc/html/latest/input/gamepad.html), [Linux input event codes](https://docs.kernel.org/input/event-codes.html), [libinput udev seat classification](https://wayland.freedesktop.org/libinput/doc/1.29.0/device-configuration-via-udev.html), [Qt Keys](https://doc.qt.io/qt-6/qml-qtquick-keys.html).
- 실제 Node v22.16.0에서 신규 test_semantic_keys.js 3개 통과. source/test 파일을 Git blob SHA와 대조해 동일한 바이트임을 확인. 144 activation 조합, 80 search/IME 조합, 100 held repeats 포함.
- Rust: native-endian input record decoder, explicit Guide, digital dedup, repeat, neutral/ownership, SYN_DROPPED, signed/unsigned calibration/hysteresis, partial frame, mixed frame, seat classification, headless 실제 compositor session/lock/no-injection, CLI tests 추가. Cargo/rustc가 없어 실행하지 못했다.
- Qt: launcher Select 및 orphan release, NativeSwitcher Select 회귀 추가. Qt 런타임 미설치로 미실행.
- 로컬 git clone DNS 제한. GitHub API에서 고정 commit을 기준으로 변경. 전체 CI 및 물리 컨트롤러 검증 전 draft를 유지한다.
- D-pad+analog 혼합, USB/BT unplug/VT pause/resume, Guide 미지원 모델, calibration, actual input-to-photon, Qt IME, 접근성 및 앱 상호운용을 실기기에서 확인할 것. 자동 hotplug/discovery, SDL mapping DB, 사용자 버튼 remapping, controller-driven 일반 앱/셸 전체 포커스, rumble은 범위 밖이다. 이 PR은 물리 게임패드 입력 기반을 제공하지만 전체 제품의 게임패드 지원을 완성했다고 주장하지 않는다.

## `INPUT-LIFECYCLE-AND-MULTIMODAL-UX` — 입력 경험 통합: 물리 입력 수명주기와 제스처 샘플링 (2026-12-09)

#### 비교 연구와 적용 원칙

| 환경 | 관찰한 설계 | Marshmallow 적용 |
| --- | --- | --- |
| Windows | [Touch interactions](https://learn.microsoft.com/en-us/windows/apps/develop/input/touch-interactions), [Precision touchpad](https://learn.microsoft.com/en-us/windows/apps/develop/input/touchpad-interactions): 직접 조작, 장치별 피드백 | 터치 타깃 48 논리 px 유지, 스크롤과 시스템 제스처 소유권 분리 |
| macOS | [Pointing devices](https://developer.apple.com/design/human-interface-guidelines/pointing-devices): 일관된 제스처와 포인터 | 터치패드의 같은 시각 샘플에서도 반전/정지 시 기존 모멘텀 폐기 |
| iPadOS | [Apple Pencil](https://developer.apple.com/design/human-interface-guidelines/apple-pencil-and-scribble): 호버, 압력, 기울기, 손글씨 | 펜은 실제 tool/proximity/tip/axis 이벤트를 유지하고 touch/mouse와 별도 소유권; 호버는 비활성화 가능한 시각 피드백 |
| Android | [Predictive back](https://developer.android.com/design/ui/mobile/guides/patterns/predictive-back), [Palm rejection](https://developer.android.com/develop/adaptive-apps/cookbook/stylus-palm-rejection): 미리보기와 취소, 손바닥 접촉 취소 | 실제 입력과 표현용 예측을 분리; 취소는 항상 미실행 |
| One UI | [One-handed mode](https://www.samsung.com/us/support/answer/ANS10001927/): 선택적 접근 영역 축소 | 좌우 손을 선택하는 지역별 도달성, 포커스 및 화면 좌표를 동일하게 유지하는 opt-in 기능 검토 |
| SteamOS | [Steam Input action layers](https://partner.steamgames.com/doc/features/steam_controller/action_set_layers), [Deck controller test](https://help.steampowered.com/en/faqs/view/69E3-14AF-9764-4C28): 맥락별 매핑 및 진단 | 게임패드에서 방향/확인/취소라는 의미 동작을 사용하고 UI 포커스를 재사용; 게임 중에는 데스크톱 매핑을 빼앗지 않음 |
| GNOME | [Pointer & Touch HIG](https://developer.gnome.org/hig/guidelines/pointer-touch.html): 시스템 제스처 예약과 키보드 대안 | 앱/시스템 접촉 소유권을 격리; 모든 제스처의 버튼/키보드 대안 유지 |
| KDE | [Gesture design discussion (2026-05-03)](https://blogs.kde.org/2026/05/03/gestures-in-graz-and-beyond/), [Accessibility](https://docs.kde.org/stable_kf6/en/plasma-desktop/kcontrol/kcmaccess/index.html) | 장치별 설정과 단축키를 의미 동작 수준으로 연결; 독립 세션 우선 |

이 비교는 공개 문서 기반이며 실기기 비교 벤치마크가 아니다. 기존 HIG, SwipeGesture, ViewportSwipe, 방향 포커스 및 보안 경계를 유지한다. 독창적인 통합의 핵심은 장치가 아니라 **현재 활성 입력 트랜잭션의 소유권**에 따라 이벤트를 처리하고, 다른 장치로 전환할 때 이전 트랜잭션이 남긴 모멘텀이나 접촉이 새 동작을 실행하지 않게 하는 것이다.

#### 이번 변경의 실제 범위

- Native libseat pause에서 nested host recovery와 동일한 복구 경로를 호출한다. 보류 중 Overview/assist 동작을 먼저 취소하고, held 키/버튼을 해제하며 touch slot을 정리한다.
- DeviceRemoved를 공통 dispatcher에도 전달해 제거한 터치패드의 viewport swipe를 중단하고 터치 장치 제거 시 실제 접촉 수명주기를 종료한다. 현재 seat는 touch slot을 공유하므로 전체 touch stream 취소라는 보수적 동작을 선택한다. 다른 터치 장치의 동시 접촉도 취소될 수 있다.
- 같은 millisecond의 이동 이벤트는 같은 방향에서 기존에 측정된 속도를 유지하되 반전/정지에서 모멘텀을 버린다. 측정되지 않은 속도를 action threshold에 추가하지 않는다. QML 표현용 속도와 실행용 속도는 독립적이다.
- SwipeGesture에서 비유한 좌표는 취소한다. 실제 release 후에는 이미 취소된 동작을 재실행하지 않는다.

#### 검증 구분 및 병합 게이트

| 검증 | 현재 상태 |
| --- | --- |
| production JS의 새 actionVelocitySample / commitDirection | V8에서 15,840개 합성 방향·거리·시간·버스트 조합 확인 |
| Node 테스트 | 회귀 테스트 파일 추가; 프로젝트 전체 Node runner는 아직 미실행 |
| Rust 순수 swipe 및 wl_touch 통합 회귀 | 동일 시각 반전/정지 및 분리 후 slot 재사용 테스트 추가; Cargo 빌드/실행은 미검증 |
| Qt Quick 이벤트/렌더링 | 미검증 |
| 물리 장치 입력 지연·정확도·접근성 | 미검증 |

다음 측정은 절대적인 품질 보장을 위한 출시 게이트이며 수치가 측정된 결과라는 의미가 아니다.

1. USB/Bluetooth mouse, precision touchpad, 60/120 Hz touchscreen, Wacom/USI pen, Xbox/DualSense/Steam controller로 같은 작업(열기, 취소, 탐색, 스크롤, 창 이동)을 각각 30회 이상 수행; 입력 장치 전환/분리/잠금/회전 포함. 성공률 및 false commit / stuck input 수를 기록.
2. 입력 이벤트→compositor 처리→실제 화면 표시의 p50/p95/p99를 장치와 refresh rate별로 측정. 카메라/광센서 실측과 synthetic dispatch 시간을 분리. 목표: 처리 경로 p95 2ms 미만, 표시 지연은 기준 브랜치보다 악화되지 않음.
3. gesture accuracy는 정/역방향, 중단, 손바닥, diagonal, jitter, slow/fast에서 confusion matrix를 기록. 취소/분리/잠금의 의도하지 않은 실행 0건을 합병 조건으로 설정.
4. 키보드/컨트롤러로 모든 핵심 셸 작업에 접근 가능한지 포커스 가시성, 포커스 탈출, 48px 타깃, RTL, reduced motion, high contrast, 스크린리더와 함께 점검.

#### 별도 구현 게이트

- Native tablet-v2: tool ID, tip down/up, pressure/tilt/rotation, proximity in/out와 frame 전달을 먼저 구현·검증; 펜 hover와 손바닥의 touch 취소를 실제 장비에서 확인. QML synthetic mouse로 펜 필압을 추정하지 않는다.
- Controller adapter: libseat 정책 하의 명시적인 장치 취득, mapping/analog deadzone 및 hysteresis, repeat delay/rate, disconnect neutralization, game capture/context, shell focus graph. 전역 키 주입·입력 감청·권한 완화 없이 설계한다.
- App-facing pinch/hold/precise scrolling, 좌우 한 손 도달성 및 visual-only prediction은 각각 접근성·취소·보안 경계를 검증한 뒤 적용한다. 현재 수정이 이 기능들의 지원을 완성하는 것은 아니다.

## `INPUT-OBSERVATION-NOTIFICATION` — Input observation notification — live Qt reentry

기준 cd6e95371edb592c25500a3e45a91b89a428ec21. 최신 [Qt CI](https://github.com/choru06/Marshmallow/actions/runs/48476645208/job/148913729808)의 InputContactDiagnostics::test_key_source_repeat_and_reset_handoff에서 heldKeySources binding loop와 stale 상태 실패가 발생했다. private keyState snapshot을 먼저 commit하고 observation/heldKeySources는 직접 저장하는 notification mirror로 변경한다. 각 발행 후 최신 snapshot identity를 확인해 중첩 reset이 이전 source를 되살리지 않도록 한다. 외부는 mirror를 읽기 전용으로 사용해야 한다. 기존 입력 수집 범위/개인정보/물리 source/repeat 정책 유지. JS 함수 adapter 3/4→4/4 (35 assertions). 기존 Qt test 및 observationChanged 재진입 회귀 추가. Qt CI 재검증 대기.

## `INPUT-PRECISION-CONTROL-TRANSACTIONS` — 정밀 조절 입력과 설정 트랜잭션

#### 문제
볼륨·밝기 LevelBar는 angleDelta만 소비하므로 pixelDelta 중심의 고해상도 장치에 불리하고, 한 조작의 잔여량이 다음 조작으로 넘어갈 수 있었다. AdjustRow는 지연된 release 처리 중 다른 설정 키나 범위로 바뀐 경우 이전 접촉을 안전하게 폐기하는 계약이 부족했다.

#### 구현
- Qt가 제공한 pixelDelta 벡터가 존재하면 우선하고, 그렇지 않을 때 angleDelta를 사용한다. 40 logical px 또는 120 angle units가 한 단계다. 40px은 제품 감도 정책이며 물리 단위가 아니다.
- 장치, 축, 단위, 방향 반전 정책, 입력 방향이 달라지면 잔여량을 초기화한다. WheelHandler 비활성(0.25초 idle timeout), 대상 변경, 포커스 상실, 새 접촉에서도 초기화한다. 한 이벤트는 최대 8단계이며 초과 샘플의 잔여량은 폐기한다.
- 수정 키나 버튼이 눌린 휠 이벤트는 조절기로 처리하지 않는다. 키패드 보조 플래그는 허용한다. Qt의 기본 WheelHandler 방향 필터는 유지하므로 모든 수평 이벤트가 전달된다는 의미는 아니다.
- 증분의 기준을 from으로 통일하며 미확인 쓰기 목록의 동일 값 중복 저장을 방지한다. 숨김·비활성화·최소화 상태에서는 설정을 쓰지 않는다.
- AdjustRow 접촉 시작 시 설정 키·범위·간격·미러링·유효 폭·핸들 폭을 스냅샷한다. 계약 변경, passive grab 취소, 포커스 상실은 현재 세대를 무효화한다. 이전 계약이 복구돼도 같은 접촉은 재활성화하지 않는다.
- 지연 release/복구는 컴포넌트 소유 Timer로 처리하고 접촉 세대를 대조한다. 새 접촉이 먼저 시작하면 아직 확정되지 않은 이전 release는 폐기한다. 일반 좌우 화살표도 명시적인 조절 경로로 전달하고 접촉 중에는 차단한다. Home/End는 스텝 격자와 무관하게 정확한 끝값을 선택한다.
- 유효하지 않은 범위는 슬라이더 입력을 차단한다. 취소된 미확정 값은 보고된 값으로 되돌린다.

#### 검증
- Node v22.16.0에서 실제 실행: `node --test tests/test_precision_level_input.js tests/test_level_geometry.js` → 10/10. 소스와 테스트, loader의 Git blob SHA를 원격 커밋과 대조했다.
- 신규 65,536개 휠 샘플 및 기존 100,000개 각도 샘플의 보존/범위 불변식, 10,000개 중복 쓰기 시퀀스를 확인한다.
- `test_adjust_foam.js` 5/5: 실제 QML 함수·핸들러 추출 및 V8 VM 대역으로 실행했다. Qt 통합 테스트와는 구별한다.
- Qt Quick Test: 휠 잔여량/장치 교체, 설정 키·범위 교체, 접촉 중 키보드 중재, 비정렬 최대 끝점 회귀를 작성했다. 현재 환경에 Qt 런타임이 없어 미실행이며 CI에서 검증해야 한다.
- 실기기 감도, 운영체제별 wheel phase, 플랫폼의 device identity 제공, 촉각·지연은 별도의 검증 대상이다.

참조: https://doc.qt.io/qt-6/qml-qtquick-wheelhandler.html , https://doc.qt.io/qt-6/qml-qtquick-wheelevent.html , https://doc.qt.io/qt-6/qml-qtquick-controls-slider.html .

## `INPUT-SCROLL-CONTACT-LEASES` — 입력 경험 통합 VI — 스크롤 잠금의 접촉 소유권

2026-12-09 · Wave 5B 통합 main `16a4d8c5`에서 독립적으로 시작.

#### 근본 원인
기존 FocusScrollView, ToolPage, Controls의 sheet/radio Flickable은 네 곳에 중복된 정수 카운터로 스크롤 잠금을 관리했다. 소유권이 없는 release도 다른 holder의 카운터를 줄일 수 있으며, presentation이 숨겨지거나 parent가 바뀌어도 기존 holder가 다음 presentation의 잠금에 영향 줄 수 있었다. Controls의 focus reveal은 holder의 존재를 검사하지 않아 중첩 리스트가 접촉 중 이동할 가능성도 있었다.

#### 구현
- ScrollContactLogic.js: acquisition마다 재사용하지 않는 안전 정수 lease. release는 정확히 해당 lease만 제거. duplicate/orphan/stale release는 완전한 no-op. lease count와 locked 상태를 한 객체로 원자적으로 publish한다. ID exhaustion에서 wrap하지 않고 획득 실패로 닫는다.
- ScrollContactLock.qml: 네 스크롤 뷰에 공통 적용. 기존 160ms resting hold와 slider 즉시 hold를 유지. 빠른 drag에서는 timer를 중단한다. 마지막 lease의 해제만 잠금을 해제한다. 숨김/비활성/창 최소화/창 focus loss에서 pending timer와 lease를 폐기한다. FocusScrollView의 content item 교체도 무효화한다.
- PointerPull은 모든 실제 스크롤 조상과 해당 lease를 쌍으로 보유하고 원래 owner에 정확히 반환한다. 재진입, 직접 reparent, host focus loss, grab cancel 이후 같은 contact를 재활성화하지 않는다. following control은 실제 PointHandler의 활성 접촉이 있어야 잠금을 얻으며 키보드 press만으로는 잠그지 않는다. slider mode는 기존 pressed 기반 계약을 보존한다. queued cancel callback을 소유 Timer로 교체한다.
- Controls와 nested radio list의 keyboard focus reveal은 접촉이 모두 해제된 후 현재 focus를 다시 검사한다. drag, hidden/disabled, focus loss에서 오래된 reveal을 폐기한다. viewport content clamp는 기존대로 유지한다.
- 새 파일을 start.sh runtime/doctor 검사 목록에 등록. 별도 PR #1570의 SemanticKeys.js도 해당 브랜치에서 필수 목록에 추가했다.

#### 검증
- 실제 Node v22.16.0 `node --test tests/test_scroll_contact_leases.js`: 3 passed. 원격 Git blob hash와 동일한 소스 `35d3ec48c5233e633d5627844e59abb6237c47e7`, 테스트 `d76756c84d94a13a4930da14f8b6c929627b29c3` 검증 후 실행.
- 128×512 = 65,536개의 seeded acquire/begin/release/stale/reset 전이를 독립 Set oracle로 대조.
- 커밋된 세 JS 테스트의 10개 callback을 V8 + 최소 Node VM/API 대역에서 실행: 10 passed. QML 함수 추출 및 JS 단위 검증이며 실제 Qt runtime 결과와 구분한다.
- 기존 QML 실입력 회귀를 lease API로 이관. 새 presentation reset, duplicate release, nested holder release, 직접 reparent 중 contact 회귀 추가. Qt Quick runtime 부재로 미실행.
- 로컬 GitHub DNS 제한으로 API의 고정 커밋으로 작업. 전체 CI/실기기 테스트 전 draft.

#### 범위 및 병합 게이트
정확한 owner lifetime은 직접 reparent, visibility, enabled, window state, Qt grab loss를 기준으로 처리한다. 임의의 조상 subtree 재배치가 grab 취소를 전혀 발생시키지 않는 경우, Qt 런타임에서 추가 확인이 필요하다. 실제 mouse/touch/stylus, keyboard-only focus, nested list, animation off/reduced motion, rapid hide/show, rotation, pointer cancel을 확인한다. 스크롤 잠금은 입력 지연의 실측이나 터치패드 protocol의 검증을 대체하지 않는다.

[Qt PointerHandler](https://doc.qt.io/qt-6/qml-qtquick-pointerhandler.html), [Qt Timer](https://doc.qt.io/qt-6/qml-qtqml-timer.html), [Qt Flickable](https://doc.qt.io/qt-6/qml-qtquick-flickable.html) 계약과 기존 HCI 정책을 따른다.

#### 스크롤 잠금의 Qt 바인딩 재진입 회귀

실제 Qt 6.12 CI에서 `count`, `locked` 계산 바인딩이 동기 관찰자의 재획득 중 재평가되어 binding loop가 발생했다. 내부의 단일 lease 상태를 먼저 기록하고 표시용 속성은 명시적으로 발행한다. 각 발행 후 현재 상태가 같은지 검사하여 이전 호출이 새 소유자의 표시 상태를 덮지 않는다. 기존 지연 잠금, 토큰 단조 증가, 에피소드별 lockStarted 1회 및 오래된 토큰 해제 정책은 유지한다. 포인터의 holding 발행 수정은 별도 PR #1852에서 다룬다. JS 하네스는 실제 함수의 명시적 속성 발행을 모사하고 Qt 테스트는 실제 재진입 경고 없이 새 접촉이 살아남는지 검증한다.

## `INPUT-TABLET-AND-TOUCH-OWNERSHIP` — 입력 경험 통합 III — 네이티브 펜과 물리 접촉 소유권

2026-12-09 · #1458 → #1512 후속. 기존 HIG와 컴포지터 보안 경계를 유지한다.

#### 실제 변경
- Smithay 0.7.0 tablet-v2 global 및 libinput 장치/툴 이벤트 연동. 펜/지우개 등의 장치 유형, hover/proximity, 실제 tip down/up, pressure, tilt, distance, rotation, slider, wheel, side button 전달. 압력으로 down을 추정하지 않고 마우스 클릭을 합성하지 않는다.
- 물리 tool/device 소유권과 stroke/버튼 grab으로 선이 다른 표면에 넘어가지 않도록 한다. 정상 hover에서는 hit-test를 다시 수행. focus 변경 후 현재 축을 다시 전달하고 비유한 값을 차단, 범위 밖 값을 제한한다.
- 장치 제거/세션 중단/잠금/Overview/표면 숨김/파괴 시 버튼 up, tip up, proximity out 및 물리 수명주기 정리. 경계에서 취소된 접촉은 물리 proximity-out 이후 새 입력으로 재개한다.
- 직접 입력의 primary output geometry와 rotation/origin을 사용. nested Winit의 이미 변환된 터치 좌표는 다시 변환하지 않는다.
- libinput touch slot은 장치별 값이므로 장치 ID와 local slot 조합을 충돌 없는 seat slot으로 매핑. 관련 장치의 cancel/removal만 seat stream을 취소하고 살아 있는 다른 접촉은 모두 lift할 때까지 drain. 서로 무관한 unplug는 진행 중인 stream을 끊지 않는다.
- mouse unplug의 synthetic release로 Overview/Snap Assist action이 commit되지 않도록 미리 disarm. DeviceAdded/Removed는 idle activity로 보지 않는다.

#### 근거
- [Wayland tablet-v2](https://wayland.app/protocols/tablet-v2): tool type, proximity, tip, axes, frame 및 implicit grab.
- [libinput tablet support](https://wayland.freedesktop.org/libinput/doc/latest/tablet-support.html): pressure와 tip의 분리, 장치 그룹에 기반한 touch arbitration. 하드웨어 그룹을 모르는 compositor가 모든 터치를 차단하지 않는다.
- [Smithay v0.7.0 tablet manager](https://github.com/Smithay/smithay/tree/v0.7.0/src/wayland/tablet_manager), [backend input](https://github.com/Smithay/smithay/tree/v0.7.0/src/backend/input): 실제 API 및 wire event 동작을 대조했다.

#### 검증/한계
- Rust 단위 회귀: axis range, finite/half-open bounds, local slot collision, 잘못된 device release, cancel/drain, 144개 접촉 slot 재사용.
- headless 실제 Wayland protocol fixture: tablet proximity, pressure, tilt, tip, duplicate down, button, wrong-device, unplug, no synthetic mouse input; 동일 raw slot의 두 touch device 및 unrelated removal/drain. 테스트 추가는 실행 결과가 아니다.
- 현재 실행 환경에 rustc/cargo/Qt가 없고 기존 로컬 clone DNS 제한으로 전체 build·테스트를 직접 실행하지 못했다. CI 통과 및 실기기 측정 전 draft 유지.
- 펜의 전용 cursor surface 렌더, tablet pad/ring, libinput 미지원 장치의 palm detection, 사용자 지정 pressure curve, device→output 설정, 동시 익명 tool descriptor 충돌, application-specific brush/hover UX, controller adapter는 별도 구현 필요. 잠금/Overview에서는 이번 tablet 입력을 보수적으로 차단한다. 전용 펜 cursor나 모든 앱의 필압을 실측 완료했다고 주장하지 않는다.
- Smithay 0.7 tablet handle lifetime/late-binding 및 실제 device unplug의 protocol removal semantics는 물리 장비와 client protocol integration으로 추가 확인해야 한다.

자체 리뷰 보강: signed wire ID와 anonymous slot 간 alias 방지, 활성 접촉 개수로 slot 탐색 상한 설정, pointer unplug 시 strip reorder preview 폐기, 움직이거나 크기가 변경된 root geometry의 held pen stroke 취소. 새 단위/통합 회귀는 아직 Rust에서 실행하지 못했다.

## `INSTALLED-SESSION-DAEMON` — 설치된 세션의 데몬 경로 일관성

기준 ea85ec5a15775cec6fbdb750ffbe4d824bf0d967. install_compositor.py는 compositor와 daemon을 같은 prefix/bin에 설치하나 생성된 launcher는 compositor만 절대 경로로 export합니다. start.sh는 MARSHMALLOW_DAEMON이 없으면 PATH의 marshmallow-daemon을 사용합니다. 로그인 매니저/사용자 정의 prefix에서 잘못된 버전의 daemon을 실행하거나 셸이 시작하지 못할 수 있습니다. --check도 소스 트리의 다른 빌드를 찾을 수 있어 실제 실행과 불일치합니다.

설치 launcher에서 MARSHMALLOW_DAEMON 기본값을 설치된 정확한 바이너리로 고정하고 기존 nonempty 사용자 override는 보존합니다. shell-quote 공통 경로 유지, PATH/환경 전역 변경 없음. 실제 생성 wrapper를 실행하는 테스트는 공백/따옴표 prefix, 미설정/빈/명시 override, --check를 검증하며 fake compositor만 사용합니다. 실제 login manager/Wayland 실행 미검증.

#### Wave 9 통합 검증

HEAD에는 launcher의 `MARSHMALLOW_DAEMON` 기본 경로 export가 이미 반영되어 있어 그대로 유지하고, 이 PR의 실제 wrapper 실행 회귀 검사를 추가했습니다. POSIX 셸 실행 검사는 POSIX 호스트에서 수행합니다. Wave 3의 포털 설정 설치·매니페스트·사용자 파일 보존, `[appearance]`/`[input]` 시작 설정 및 권장 실행 도구 검사를 유지했습니다.

검증 중 기존 설치 매니페스트는 포털 설정까지 5개 파일을 기록하지만 제거 허용 목록은 4개만 허용하는 불일치를 확인했습니다. 허용 목록에 설치된 `marshmallow-portals.conf`만 추가하여 정상 제거와 부분 실패 후 재시도를 복구하고, 사용자 포털 파일 보존 및 경로 검증을 유지했습니다. 수정 전 WSL 설치 검사 3개 실패, 수정 후 `python3 -B -m unittest tests/test_install_compositor.py` 29개 모두 통과했습니다. 실제 로그인 매니저/Wayland 세션 실행은 검증하지 않았습니다.

## `INSTALLER-CONFIG-NO-REPLACE` — 시작 compositor 설정의 원자적 no-replace 게시

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 기존 config.exists() 뒤 atomic_write(os.replace)는 검사와 게시 사이에 생성된 사용자 설정을 덮어쓸 수 있으며, dangling symlink도 exists()가 false라 교체합니다. 사용자 설정을 절대 덮어쓰지 않는다는 installer의 약속과 충돌합니다.

같은 디렉터리의 완성/fsync된 임시 파일을 hard-link로 원자적 no-replace 게시. EEXIST이면 기존 파일/링크/동시 생성자가 이기며, 모든 결과에서 임시 파일 정리. 지원하지 않는 filesystem/hardlink 권한은 기존 오류 메시지로 전달하고 안전하지 않은 replace fallback을 하지 않습니다. 설치된 바이너리/manifest의 업데이트 경로는 그대로. #1684/#1691과 별도 함수, 통합 시 세 경로 보존. 실제 concurrent process/파일시스템 검증 후속 기록.

## `INSTALLER-UNINSTALL-RECOVERY` — 컴포지터 설치 제거의 대상 권한과 복구 보존

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 기존 uninstall은 manifest가 prefix 안이면 임의 파일도 삭제할 수 있었고, 일부 unlink 실패에도 manifest를 제거하고 성공을 반환했습니다. 새 installer는 정확히 네 파일만 생성하므로 실제 생성 집합을 삭제 허용 집합으로 사용합니다.

작은 regular manifest를 no-follow/nonblocking FD로 읽고 실제 prefix, 정확한 네 경로, 중복/외부 경로를 선검증. root/share/bin을 directory FD로 고정하고 symlink directory를 거부, lstat inode/type 확인 후 descriptor-relative unlink. 일부 실패 시 기존 manifest를 보존하고 비정상 종료, 이미 없는 파일은 retry에서 허용. 해당 이름의 파일 소유권을 암호학적으로 증명하지 않으며, 동시 악성 rename/unlink의 완전한 원자성을 보장하지 않음. prefix 내부 symlink 디렉터리 설치는 안전상 자동 제거 거부. 사용자 config와 직접 설치한 로그인 매니저 entry는 기존처럼 보존.

Python regression: unrelated prefix path, symlink parent, partial unlink + retry, FIFO/symlink manifest. 로컬 실제 Python 검증은 후속 기록. #1684 launcher 경로 변경과 독립(같은 파일 다른 함수).

## `INTEL-PERF-BINDING` — Intel PMU syscall binding reuse

기준 a71d92b0f9588771014f91f1316386182dcb86b1. _open_event는 매 이벤트마다 CDLL(None,use_errno=True) 및 syscall.restype를 다시 초기화한다. 성공한 binding 하나를 지연 캐시하고 각 호출의 perf_event_attr, syscall 번호, descriptor ownership, errno 및 flags는 그대로 유지한다. 동시 최초 접근에서는 lru_cache가 중복 초기화할 수 있지만 정상 warm 경로는 공유한다. 초기화 실패는 캐시하지 않는다. 새 FD나 장치 핸들을 보존하지 않는다.

Linux CPython 3.13.5 x86_64에서 실제 perf_event_open을 64회씩 60쌍 AB/BA 교대로 호출: 커널은 모두 EACCES(13). 원본/후보 errno 동일, 64회 CDLL 호출→1회(첫 batch), p50 0.798066→0.163311ms, p95 3.379428→0.274276ms. 추가 8 thread ×64회 모두 errno 13 유지. 정확한 attr/argument layout, 초기화 실패 재시도, 동시 thread-local errno를 검증하는 신규 3 tests는 추출 함수에서 통과. 실제 GPU counter read/성능 또는 whole sample 개선율은 아님. 기존 test_process_intel_groups.py CI 실행 경로 유지.

재현: python3 -B -m unittest apps.native.tests.test_process_intel_groups
 git show a71d92b0f9588771014f91f1316386182dcb86b1:apps/native/process_intel.py >/tmp/mm-intel-base.py
 python3 -B -m apps.native.tests.benchmark_intel_perf_binding --baseline /tmp/mm-intel-base.py

## `KINETIC-DRIVER-DIRECT-RUNNING` — KineticDriver의 동기 runningChanged 재진입

기준 `cd6e95371edb592c25500a3e45a91b89a428ec21`. [실제 CI 실패](https://github.com/choru06/Marshmallow/actions/runs/48476645208/job/148913729808): MotionRecipes::test_kinetic_driver_restart_from_running_observer에서 running binding loop와 최신 run 검증 실패. `running: driving`이라는 계산 binding이 자체 notify 중에 관찰자가 start/stop을 실행하여 driving을 다시 갱신하면 재평가할 수 없다. 이전 세대 보호 로직은 실제 JavaScript 실행 순서에는 충분하지만 QML binding의 평가 상태까지 해소하지 못한다.

[Qt QML property alias 설명](https://doc.qt.io/qt-6.10/qtqml-syntax-objectattributes.html#property-aliases)에 따라 동일 driving storage의 readonly alias를 노출한다. 별도 계산식이나 변경 가능한 공개 상태를 도입하지 않는다. 기존 logical run/clock 구분, 세대별 retirement와 terminal sample, velocity, timing 및 시각 디자인은 유지한다. 외부 코드 이식 없음.

검증: 기존 tests/test_kinetic_driver_lifecycle.js에 실제 CI와 일치하는 계산 binding 재진입 억제 모델을 추가하여 실제 QML JavaScript 메서드를 실행했다. 기준 3/6, 후보 6/6, 26 assertions. 이는 Qt engine 대역의 모델 검증으로 실제 alias notify 동작을 증명하지는 않는다. 기존 QtTest 재시작 회귀를 변경하지 않고 running=true에서 동기 stop 재진입 검사를 추가했다. PySide6/Qt runtime 및 checkout 제약으로 실제 QtTest 미실행; CI에서 Qt6.8/6.10 및 전체 모션 소비자 테스트 필요. Draft.

## `KINETIC-KNOT-REUSE` — Legacy kinetic curve — Hermite knot 재사용

기준 `da4bce187ead90236a5bd12cf4e152bbd63aafb8`. `kineticCurve`의 24 Hermite 구간은 이웃 구간의 끝값/접선을 공유하지만 기존 구현은 내부 23개 knot를 두 번 삼각함수 및 지수함수로 샘플링했다. 이미 같은 파일의 `mechanicalCurve`가 쓰는 한 번의 knot 샘플링 패턴을 적용한다. clamped monotone slope도 호출당 한 번 계산한다. 적분기/recipe/곡선 개수/제어점 연산 순서/초기 tangent/마지막 rest 강제/Qt API는 그대로다. 외부 코드·라이선스·의존성 추가 없음.

#### 검증

V8 production baseline/candidate, 경계 grid 6,160 + seeded 25,000 = 31,160 curve 배열의 모든 수치를 Object.is 수준으로 동일 비교. 모든 shipped base/dessert/channel의 release/exit/zero-duration plan과 sample 비교도 동일. 신규 RED 1 fail → GREEN 3/3; 기존 HIG test 중 motion-only 7개, 108538 단언 통과(파일 기반 QML audit와 실제 Qt는 미실행). 대표 nonzero rebound 삼각·지수 호출 144→75 (48→25 samples), zero rebound 0→0. 벤치 2,000 seeded args ×30 = 60,000 curve calls, 5 AB/BA paired, warmup 1회, Date.now ms, checksum 동일. P50 2471→1349ms (1.83×). raw (2549,1349),(2367,1449),(2512,1339),(2420,1360),(2471,1321). 계획 생성 산술 비용이며 프레임/FPS/QV4/전력 효과 미검증. 전체 checkout DNS 제한, 실제 Node/Qt CI 대기.

```sh
git show da4bce187ead90236a5bd12cf4e152bbd63aafb8:companion-shell/motion.js >/tmp/motion-old.js
node --test tests/test_kinetic_knots.js tests/test_hig_motion.js
node tests/benchmark_kinetic_knots.js /tmp/motion-old.js
```

## `KINETIC-NOTIFICATION` — Kinetic notification — Qt binding reentry

기준 cd6e95371edb592c25500a3e45a91b89a428ec21. 실제 Qt CI [job](https://github.com/choru06/Marshmallow/actions/runs/48476645208/job/148913729808)의 MotionRecipes::test_kinetic_driver_restart_from_running_observer가 running binding loop로 실패했다. runningChanged의 동기 restart가 readonly running: driving의 평가 중 driving을 변경한다. public running을 직접 저장하고 기존 generation/terminal 검사 및 단일 clock을 유지한다. 소비자는 읽기 전용으로 사용해야 한다(기존 readonly 선언은 더 이상 강제하지 못함). 실제 Qt의 기존 회귀를 유지하며 adapter 6/6, 24 assertions. 실제 CI 재실행 결과는 미확정.

## `LIST-SYNC-MIXED-INSERTIONS` — Mixed insertion/reorder planner

Base 91080aca64e8e56641834fd1c80b22386376eee2. ListSync.syncKeyed is shared by shell keyed lists, including Windows.qml, to retain existing delegate identities. #1253 added the Fenwick rank index only when at least 2,048 survivors move; #1422 handles order-preserving edits. When the relative order changes even slightly, thousands of disjoint insertions otherwise require thousands of repeated array position searches and shifts. Count new-key runs during the existing LIS pass and use the existing rank index for >=4,096 survivors and >=2,048 insertion runs. A single long insertion run, small lists, ordered edits and non-string keys preserve the old path. Exact step order, LIS tie-breaking, batched Qt notifications and row identity are unchanged. No additional persistent state.

#### Isolated measured evidence

V8 source evaluated directly from GitHub, FNV-1a (UTF-16) 0da36c88 -> 02539da7. 100 randomized mixed edit cases (1,024–8,192 keys, removals, duplicate inputs, rotation and interspersed inserts) yielded byte-identical serialized step lists. Six deterministic fixture step lists also matched. 101 alternating pairs after four warmup pairs, Date.now (1ms resolution; batch means, not physical UI). Each sample contains the listed number of plans.

| Fixture | Batch | Baseline p50/p95/p99 ms | Candidate p50/p95/p99 ms |
|---|---:|---|---|
| 4096 interleaved | 2 | 14 / 15.5 / 17 | 7 / 8.5 / 10 |
| 8192 interleaved | 1 | 265 / 285 / 295 | 14 / 17 / 19 |
| 4096 single run | 5 | 3.2 / 3.6 / 3.8 | 3.2 / 3.6 / 4 |
| 4096 one move | 10 | 2.1 / 2.3 / 3.1 | 2.1 / 2.3 / 2.8 |
| 128 reverse | 100 | .09 / .11 / .13 | .09 / .11 / .13 |
| 4096 reverse | 3 | 7 / 8 / 9 | 7 / 8.33 / 9.33 |

Extreme 8192 timings are sensitive to allocation/GC and are not evidence of normal window-list latency. No full Qt/Wayland measurements, no end-to-end startup gain claim. A reproducible Node high-resolution benchmark and index-search/identity regression were added; actual Node CI pending. Updated previous forced-dense benchmark hook to match the new condition.

## `LIVE-REDUCED-MOTION` — 실행 중 Reduce Motion 설정 전환

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. 기존 config reload는 키/Smithay grab/터치/Overview press를 기다리지만 compositor viewport swipe를 누락하고, 새 duration=0을 다음 애니메이션에만 반영합니다. 따라서 이미 시작한 fade/settle/reveal이 이전 시간으로 계속되고 닫힌 창의 texture가 남을 수 있습니다. [Apple Reduce Motion](https://support.apple.com/guide/mac-help/reduce-screen-motion-mchlc03f57a1/mac), [WCAG 2.3.3](https://www.w3.org/WAI/WCAG22/Understanding/animation-from-interactions.html)의 불필요한 모션 중단 원칙을 참고합니다. #1428/1458/1512 입력 recognizer 수정과 다른 config transaction 경계입니다.

성공한 설정 적용 직후 비활성화된 채널의 시각 잔여 상태만 정리. window fade/close texture, viewport slide/strip settle, overview reveal/exit를 각각 독립 처리하고 committed geometry, workspace, selection 유지. 좌표 변경은 같은 dispatch에서 pointer refresh. 실제 진행 중인 swipe/reorder는 설정 적용 보류. 다른 duration의 기존 애니메이션은 재시작하지 않음. 실패한 keymap/config는 기존 상태 유지. 추가 타이머/의존성 없음.

회귀: 실제 TestServer 창 minimize→설정 적용, viewport offset, Overview reveal/selection; worker 결과를 ready channel에 넣고 swipe 종료 전후 적용 시점 검증. Rust compiler/Qt/GPU 부재로 실행하지 못함. 실제 reduced-motion 전환의 스크린 캡처/프레임 시간과 HCI stacked PR 통합 검증 필요.

## `MALLOW-ADAPTIVE-PANE` — Adaptive Pane — 폭·방향·편집 상태 보존

공통 분할 영역의 폭과 위치를 단일 기하 함수로 계산한다. 넓은 화면에서도 상세 영역은 최소 320px, 탐색 영역은 200px을 유지하며 이보다 좁으면 compact로 전환한다. 기존 720px breakpoint와 12px gap, 기본 탐색 252px은 유지. RTL에서 위치와 x방향 모션을 함께 반전한다. 보이지 않는 호스트에서는 기존 페이지 모션을 비활성화한다. 양쪽 객체를 유지하므로 크기/방향 변경이 편집 초안이나 커서 위치를 재생성하지 않는다. JS 664개 단언 통과, 실제 Notes 리사이즈/RTL/초안 회귀 추가. Qt 실행 미확인.

## `MALLOW-DIALOG-VIEWPORT` — Confirmation Viewport — 길어진 확인 내용과 고정 액션

기본 메시지형 Dialog에서 긴 안내·경로·번역 문자열이 창 바깥으로 버튼을 밀어내지 않도록 header/footer와 여백을 먼저 예약하고 본문만 스크롤한다. 기존 사용자 정의 contentItem의 계약은 유지한다. 키보드 Home/End/화살표/Page 이동은 본문 포커스에서만 동작하며 Escape/취소 기본 포커스와 Qt modal 생명주기는 유지한다. 열 때 읽기 위치 초기화. JS 신규 테스트 2017개 단언 통과, 실제 Gallery 작은 창·긴 텍스트·키보드·재열기 회귀 추가. Qt 런타임 미실행.

## `MEDIA-PICKER-SESSION` — Media Picker — 살아 있는 재생기와 선택 세션

재생기 선택은 실제 인스턴스, 공유 상태 객체, 현재 선택 창 epoch가 모두 일치할 때만 허용한다. 숨김/비활성/최소화에서 선택 창을 닫고 모션을 정착한다. 동일한 D-Bus 이름의 교체 인스턴스에는 오래된 선택을 전달하지 않는다. 키보드 위/아래/Home/End로 현재 시각적 순서를 탐색하고 기존 선택/취소 포커스를 유지한다. 닫힌 body는 접근성 탐색에서 제외. 기존 keyed delegate 및 타임라인·앨범 표지 정책 유지. 실제 JS 신규 테스트 21500개 단언 통과. QML 회귀 추가, Qt 런타임 미실행.

## `MOTION-FIXED-SCHEMA-NORMALIZE` — 모션 override 정규화의 고정 스키마 경로

기준 1199a3e6a600bcc38a12ead63092616beeb23bd9. 정적 제어 배열에서 상위 필드 3개를 한 번만 제외합니다. 매 정규화마다 임시 배열을 생성하거나 없는 값에 bounded()/known()를 호출하지 않습니다. 입력 속성 읽기 순서와 횟수는 기존과 같고, 상속 값 및 getter, 잘못된 값, declaration-order JSON, timeline canonicalization, 저장/모션 품질은 그대로입니다. 입력 키 열거를 시도한 후보는 큰 외부 맵에서 선형 비용을 추가하므로 폐기했습니다. 최종 구현은 고정 스키마 순회만 수행합니다.

#### 검증 및 측정
원격 전체 motion.js 원문 FNV-1a UTF-16 adc5d6a5 → 52cef8bd. V8 전체 모듈 및 SettingsSchema 의존 모듈을 로드하고 15,015개 seeded/경계 입력의 serialized 결과(순서 포함) 동일 확인. 정적 정의의 numeric default 및 choice ID 계약 확인. 상속, 비열거, accessor, NaN, Infinity, 잘못된 타입, 50,000개 무관 키 포함. 신규 Node VM 회귀 3건 추가, 실제 Node/Qt/CI 대기.

101 교차 warm 표본, 4회 warmup pair; 각 표본은 500회(밀집 100회, 전체 설정 20회) 평균 ms/op, Date.now 1ms 해상도.

| 입력 | 기존 p50/p95/p99 | 개선 p50/p95/p99 |
|---|---|---|
| 빈 override | .024/.024/.026 | .006/.008/.008 |
| 소수 override | .024/.026/.036 | .008/.010/.012 |
| timeline override | .036/.038/.040 | .020/.022/.026 |
| 밀집 override | .070/.070/.070 | .060/.060/.060 |
| 50,000개 unknown keys | .026/.028/.028 | .010/.010/.010 |
| 전체 설정 (100 tasks, 8 profiles) | 1.00/1.05/1.20 | .80/.85/.85 |

재현: node tests/benchmark_motion_override_normalization.js BASELINE CANDIDATE. CPU 처리만 측정, QML/디스크/전체 시작 및 cold latency 미검증. #1812는 같은 파일의 resolve 경로로 별개 변경입니다.

## `MOTION-SINGLE-RESOLUTION` — Synchronous motion resolution: stable inputs and authored curves

Base 4b3b9bbfd13fa006c166804aba5b97acb65d2b2f. Config binds six resolved channel profiles, and native AppHost also resolves controls/sheet. resolve repeatedly reads the QML var motionOverrides (often crossing QObject/JS boundary), and computes each custom/keyframe/timeline master geometry three times for enter/release/settle. Read the current inputs once per synchronous resolution, retain short-circuit motionEnabled/fades and legacy travel fallback, and compute the master authored curve once. Independent per-role arrays remain independent, and per-axis tracks are still fully resolved. No persistent cache, deferred work, removed curves, changed timing, quality or reduced-motion behavior. Stable settings during one synchronous call are assumed (the existing QML property contract).

#### Local evidence

Exact full production JS from GitHub executed in V8, UTF-16 FNV-1a adc5d6a5 -> 32648953. 12,642 seeded channel/options comparisons including all curve choices, invalid types/numbers, reduced/disabled/zero motion, per-axis timing, legacy travel and unknown channel returned identical serialized resolved profiles. Existing first seven pure HIG tests + two new regressions passed (108,587 assertion calls including RED runs); baseline new tests fail on 174 vs 1 getter reads and 3 vs 1 custom curve builds. Instrumented full independent timeline sheet: 448 -> 1 motionOverrides getter reads; 8 -> 6 timelineCurve calls (5 distinct tracks still computed), independent role arrays preserved. Actual QML boundary cost not measured.

101 AB/BA pairs after 6 warmup pairs, each sample average of 25 iterations of six channel resolves. Date.now 1ms batch resolution. Warm V8 CPU only:
| fixture | baseline p50/p95/p99 ms | candidate p50/p95/p99 ms |
|---|---|---|
| default plain | .12/.16/.16 | .12/.16/.16 |
| timeline plain | .64/.68/.68 | .48/.48/.52 |
| timeline getter (returns a fresh object) | .72/.80/.88 | .48/.52/.52 |

The getter fixture models repeated access, not a measurement of actual QML QObject marshalling. No Qt, physical startup, frame timing or OS cold-cache claim. Reproducible Node benchmark and regressions included; full CI pending.

## `MULTI-OUTPUT-ACTIVATION-AUTHORITY` — 다중 출력 활성화 권한 일관성

#### 원인과 수정
입력 hit test와 레이어 포커스는 실제 출력 전체를 순회하지만 activation_source는 기본 출력 LayerMap만 조회했습니다. 보조 출력에서 실제로 전달된 버튼 입력도 활성화 및 팝업 권한 장부에 기록되지 않는 구조적 불일치입니다. 출력 전체에서 매핑되고 버퍼가 있는 실제 루트만 반환하도록 수정했습니다. 입력 serial, client, focus, seat, lock, 만료 및 일회성 토큰 정책은 변경하지 않았습니다.

#### 근거
- XDG Activation v1: https://wayland.app/protocols/xdg-activation-v1
- wlr Layer Shell: https://wayland.app/protocols/wlr-layer-shell-unstable-v1

#### 검증
기존 단일 출력과 두 번째 가상 출력 각각에 실제 Wayland layer surface를 구성하고, 정상 포인터 경로로 클릭을 전달하는 socketpair 회귀 테스트를 추가했습니다. 동일 루트 popup authority 허용, 다른 client root 거부, 토큰을 넘겨 실제 창 활성화, unmap 이후 이전 popup authority 거부를 검증하도록 구성했습니다. 출력은 registry 순서가 아닌 server resource로 식별합니다. 기존 test fixture의 단일 output 필드는 유지합니다.

현재 실행 환경에서 Rust toolchain 및 Wayland 런타임을 사용할 수 없어 이 Rust 회귀 테스트의 컴파일/실행과 실기기 검증은 수행하지 못했습니다. 코드 변경 범위와 테스트 논리 검토만 완료했으며 CI 통과 전 병합하지 않습니다.

## `NAVIGATION-UNICODE-CONTRACT` — 탐색 Unicode 입력 계약 통합

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. Rust [str::split_whitespace](https://doc.rust-lang.org/std/primitive.str.html#method.split_whitespace), [char::is_control](https://doc.rust-lang.org/std/primitive.char.html#method.is_control), Qt [QString](https://doc.qt.io/qt-6/qstring.html) 및 [TextInput](https://doc.qt.io/qt-6/qml-qtquick-textinput.html). 기존 #1414는 클릭 의도, #1415는 compositor 검색 정렬; 이 변경은 입력/argv/응답 일치 계약입니다.

JS trim/\\s는 FEFF를 공백으로 보지만 Rust는 그렇지 않습니다. 고립 surrogate는 UTF-8에서 원래 값을 잃고, 128 UTF-16 단위는 128 Unicode scalar와 다릅니다. WindowSearchLogic의 scalar 검사와 Unicode White_Space 토큰 분리를 3개 탐색 표면에 공유하고 raw query를 요청/응답 비교에 유지합니다. 필드는 최대 256 UTF-16 단위, 실제 CLI는 기존 128 scalar/8 token 제한. 기존 진입 openQuery의 128 scalar 절단 계약 및 IME gate 유지. 로컬 ranking 알고리즘 자체는 변경하지 않습니다. 새로운 파일/런타임 의존성 없음(문서 제외).

원 PR #1434의 검증 기록: V8 실제 JS 함수 전후 150 검사에서 불일치 12→0. 기존 3개 Node 테스트 본문을 V8 assertion/loader 대역에서 실행해 13 테스트, 169 assertion 통과. 이 수치는 당시 작성자의 기록이며 아래 통합 검증과 구분합니다.

2026-12-09 통합 기준 HEAD는 `330694289af8c172f0f54fce27534af7a683b684`입니다. #1410(Overview 요청 작업 공간·clamped page), #1414(누른 시점의 탐색 의도), #1434(Unicode 계약), #1435(창 검색의 작업·목적지 의도), #1463(드래그 접촉 소유권)의 merge-base는 모두 위 `a71d92b0`이며 담당 파일의 HEAD 내용도 그 기준과 같았습니다. 각 PR의 `git diff <base>..<branch>`를 비교해 함께 적용했습니다. `start.sh`의 `NavigationIntentButton.qml` 설치 의존성은 상위 통합 작업자가 별도로 반영했습니다.

WSL Marshmallow에서 실제 `node --test tests/test_desktop_navigator_logic.js tests/test_desktop_palette_logic.js tests/test_navigation_intent.js tests/test_window_search_logic.js tests/test_workspace_overview_logic.js`로 **20/20 통과**했습니다. `/home/dev/.venvs/marshmallow/bin/python -B tests/shell_components.py --require-runtime --suite desktop_navigator --suite desktop_palette --suite window_search --suite workspace_overview`는 Qt 6.12.1 offscreen·software 및 기존 서비스 대역으로 **4/4 스위트, 45/45 항목 통과, QML 경고 0**입니다(초기화·정리 항목 포함). 세 검색 필드의 실제 `insert()` 경로로 FEFF를 포함한 원문과 128개 astral 문자가 필드·요청 argv에 유지되는지 추가 검증했습니다. 기존 진입 의도, 늦은 응답, 키보드 취소, 가로·세로 48px 터치 영역 및 움직임 줄이기 검사도 유지했습니다.

기존 `check.yml`의 `tests/test_*.js` glob과 전체 QML 검색에 포함되므로 필수 워크플로 추가는 없습니다. 전용 `everyday-tools.yml`에서도 새 의도 검사를 직접 실행하려면 기존 Node 명령에 `tests/test_navigation_intent.js`를 추가할 수 있습니다. 워크플로는 이 작업에서 수정하지 않았습니다. Python 파일 변경은 없으며 기존 Python 3.9 grammar 검사도 통과했습니다. 공유 작업 트리의 전체 Node·CI 범위 검사에는 다른 동시 작업의 실패가 있어 최종 통합 검증은 상위 작업자가 수행합니다. 실제 IME, 클립보드 붙여넣기, 가상 Wayland·실기기, Rust 검사는 이 작업에서 실행하지 않았습니다.

## `NETWORK-OBSERVATION-BOUNDARY` — Network Observation — 주소와 진단의 표현 경계

주소/경로/DNS 공통 IP 검증, 잘못된 IPv4 옥텟·IPv6 압축·zone 거부, IPv4 embedded IPv6 지원. 화면 비활성/숨김/최소화 시 주소·경로·DNS·연결 검사 결과 폐기. 자동 읽기는 새로 열 때 다시 수행하되 외부 연결 검사는 명시적으로만 요청. 진행 중 외부 연결 검사와 주소 재확인을 섞지 않는다. 기존 주소 제외 요약 유지. JS 격리 검증 3507개 단언(독립 참조 파서), Node net 실제 비교 테스트 및 QML 회귀 추가; 실제 Node/Qt 실행 미확인.

## `NIGHT-LIGHT-CONTROL-OWNERSHIP` — Night Light control completion ownership

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. Process.running=false부터 Qt.callLater(finishControl)까지는 아직 목적/결과가 미소비인 상태다. 그 사이 desired 변경이나 동기 알림으로 reconcile이 새 helper/control을 시작하면 기존 attach/write 결과를 잃거나 두 helper가 경쟁한다. controlPending은 실행·미소비 결과·등록/완료 guard를 함께 검사한다. 등록과 완료 시 non-notifying gate, 기존 결과를 전부 반영한 후 purpose를 반환한다. timer를 launch 전에 예약하고 failed start/timeout에서 결과 소비 경로를 유지한다. 기존 외부 helper 재사용, live-write 실패 후 자체 helper restart, 온도 계획/설정·재시도 정책 유지. #1532는 solar logic 별도.

실제 production QML JS 함수 대역 테스트: main 3 pass/2 fail -> 후보 5 pass/0 fail, 17 assertions. 실제 Qt regression 1개 추가(미실행). 실제 Hyprland/Wayland 및 Qt runtime 검증 미완료, Draft. 종료 중 별도 hyprctl 프로세스와 외부 helper의 실제 IPC 순서까지 보장하는 변경은 아니다.

자체 리뷰 추가: attachTriedChanged 자체의 재진입도 기존 등록 guard 이전에 helper를 시작할 수 있음. attachTried 게시를 runControl guard 안으로 이동. 최초 후보 1/6 실패 → 최종 후보 6/6 통과 (19 assertions). 최초 제출 test blob 2d57eabbc2bb87b101a54885079c65c44088e731는 실제 Node v22.16.0에서 추출한 production functions를 사용해 5/5 통과; 추가 테스트는 V8 대역 검증. 전체 QML runtime 아님.

## `NIGHT-LIGHT-SOLAR-BOUNDARIES` — 야간 모드: 극지방 및 시간대 독립적인 일출·일몰 전환

기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 sunEdges가 호스트 local noon을 기준으로 polar 상태를 선택하며 극야 이후 첫 sunrise 전에는 last edge가 없으면 neutral을 반환했습니다. Tromsø 2026-01-15 10:41 UTC(기존 천문 근사식) 직전 잘못된 off 상태 재현. 극일 경계의 no-op next도 발생. 기존 custom schedule DST 처리, helper 선택/override 및 UTC sunrise 식은 유지. [NOAA Solar Calculator](https://gml.noaa.gov/grad/solcalc/)의 태양 시간과 고위도 근사 한계 참고.

관측한 연속 solar transit의 중간점으로 각 solar day를 구획. polar-night 전체 구간과 일반 night의 앞/뒤 구간을 합치고 실제 상태 변화만 edge로 노출. scan 양쪽 경계는 가짜 전환이 아니므로 제거. 이전 edge가 없더라도 구간 membership으로 현재 상태 결정. Host timezone에 의존하지 않고 7회 sunTimes(기존 5회)로 제한. 극지방 날짜 경계는 daily astronomy 근사의 명시적인 정책이지 정밀 천문 관측이 아님. 기존 short horizon 밖 next는 null 유지.

V8 production JS: 13693개 next edge 검사, 후보 no-op 0, 과거 edge 0. 기존 no-op 65 (기존/후보 next 존재 표본 수는 다를 수 있음). 추가 regression과 실제 Node TZ 확인은 별도 후속 기록. 실제 gamma helper, 디스플레이 색 측정 미검증.

## `NOTIFICATION-BATCH-EXPIRY` — Notification Batch Expiry

같은 이벤트 배치에서 잠시 팝업 4개 제한을 넘어간 transient가 뒤이어 새 전달로 다시 들어갈 수 있다. 이전에는 중간 popupPlan이 QObject를 expire하여 아직 처리되지 않은 교체 알림까지 제거했다. quiet/mute 억제도 동일한 경계에 포함한다.

만료 후보는 객체 identity Set에 모으고 batch/pending/expiry callback이 안정된 뒤 최종 popups, tracked membership, transient를 재검사한다. 만료 callback이 새 전달을 추가하면 나머지 결정을 보류한다. 명시적 닫기 동작 및 즉시 정책 적용(대기 배치가 없을 때)은 유지한다.

V8에서 실제 저장소의 QML 함수와 테스트 본문을 실행: RED 10/12, GREEN 12/12, 37 assertions. Node runner 자체 및 Qt/Wayland 미실행. 실제 Qt 회귀 추가.

## `NOTIFICATION-DELIVERY-APPROVAL` — 알림 승인 대상의 유일성 및 재진입 경계

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 sameClearTargets의 길이+membership 비교는 [A,A]와 [A,B]를 같다고 판단할 수 있고 markRead/markUnread는 중복 ID 첫 항목을 승인한다. null readOrder에 markRead 호출 시 미확인 상태를 생성한다. Notifications.qml markSelectionRead는 focus transfer 뒤 최신 provider/selection 검증이 없다.

정확한 bijection(각 key 한 번 소비), 기존 SwitcherLayout.windowIndex의 모호한 키 null 처리 패턴을 공유 설계로 적용. 양방향 ack에 observation-local Map 사용, null/invalid targets no-op, 정확한 delivery revision/object/body/summary/urgency 검증 유지. scope/provider를 focus 이동 후 다시 확인. 대상 변경 시 중단. focus ABA 또는 Qt 실제 signal 타이밍 보장은 아니며 clearSelection의 기존 순차 개별 재검증 유지. 새 의존성/외부 코드 없음.

실제 원격 source와 QML 함수 body V8 실행: baseline 네 테스트 실패, candidate 네 통과. unique valid observations 2,000 differential markRead/markUnread 결과 및 no-op identity 동등. 합성 getter 확인으로 O(n+m) identity 접근. 5 paired AB/BA, Date.now ms, 동일 빈 map 결과:
| bulk unread | calls | 기존 중앙값 ms | 후보 중앙값 ms |
|---|---:|---:|---:|
| 100 rows | 2000 | 864 | 151 |
| 1000 rows | 100 | 3596 | 70 |
100 rows raw (867,138),(851,154),(838,153),(864,145),(877,151); 1000 rows (3596,67),(3674,71),(3479,69),(3560,71),(3764,70). 1000은 일반 알림 제한 외 합성 스트레스; UI는 주로 한 건 unread이며 단일 요청은 모호성 검사를 위해 전체 관측을 순회할 수 있다. 전체 알림 UI/Qt latency 개선 수치 아님.

```sh
git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:companion-shell/NotificationPolicy.js >/tmp/NotificationPolicy-old.js
node --test tests/test_notification_delivery_approval.js
node tests/benchmark_notification_delivery.js /tmp/NotificationPolicy-old.js
```
DNS checkout 실패로 전체 Node/Qt/Wayland 미실행, CI 전 Draft. #1521 같은 정책 파일의 muteKey 별도 변경이며 충돌 검토 필요.

## `NOTIFICATION-PRUNE-DELIVERY-BOUNDARY` — Notification history pruning and delivery ownership

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. #1593의 batch는 model insert 이후 한 번만 최종 상태를 present하지만 onTrackedChanged가 먼저 pruneHistory를 예약할 수 있다. arrivalOrder가 없는 새 ordinary row는 0으로 정렬돼 historyLimit에서 가장 오래된 것으로 제거된다. pending/flushing gate로 prune을 완결된 batch 이후로 유예한다. replacement, read revision, critical/resident lifetime, popup limit 및 deferred final-field 정책 유지. 동기 present observer가 직접 prune을 호출해도 중간 batch에서 삭제하지 않는다.

Qt fixture의 transientChanged는 실제 Quickshell 0.3.2 Notification의 notify signal에 맞춰 추가 (https://quickshell.org/docs/v0.3.2/types/Quickshell.Services.Notifications/Notification/). 테스트 대역 모델 삽입을 onNotification 반환 뒤로 이동하고 실제 event boundary에 flush, 다중 property 변경은 단일 batch 유지. 기존 #1635 CI job 148145336129의 undefined connect warning 근원도 해결하며 경고 필터를 완화하지 않는다.

검증: 실제 NotifyCenter QML 함수와 실제 NotificationPolicy.js를 사용한 V8 대역 테스트 기존 6 pass/2 fail -> 후보 8 pass/0 fail (23 assertions). 실제 QML test 2개 추가, Qt runtime 없음으로 미실행. #1677/#1708과 파일 중복 없음. Draft.

## `NOTIFICATION-REPLACEMENT-BATCH` — 알림 교체의 일관된 delivery 관측

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. Quickshell [Notification](https://quickshell.org/docs/v0.3.2/types/Quickshell.Services.Notifications/Notification/)은 replace 시 동일 객체의 여러 property를 갱신합니다. 기존 summary/body는 즉시 present하고 urgency의 별도 deferred handler는 추가 delivery revision을 발행합니다. 정확한 [0.3.2 원본](https://github.com/quickshell-mirror/quickshell/blob/9b0f339b19057f4731bf3b48293307d7ef241671/src/services/notifications/notification.cpp#L113)은 property update group을 사용하므로 실제 제품에서 중간 urgency/transient를 관측했다고 주장하지 않습니다. 그러나 각 property 신호가 그룹 종료 중 발생하고 action list 변경 및 삭제가 이후에 이루어지므로 동기 present/expire는 이 스택에서 객체 수명을 변경할 위험이 있습니다. appName/actions/timeout만 바뀌면 delivery를 놓쳤습니다. 개별 property를 순차 변경하는 QML fixture는 방어적 회귀이며 실제 0.3.2 D-Bus 재현은 아닙니다. [upstream signals](https://git.outfoxxed.me/quickshell/quickshell/src/commit/f90bef2d994c88f075dbc2fcd81140e160351328/src/services/notifications/notification.hpp) 참고.

한 event-loop batch에서 live object별 마지막 관측 순서로 한 번만 present. 최종 urgency/quiet/mute를 사용하고 retired/recycled id는 object membership으로 차단. batch 처리 중 들어온 갱신은 다음 turn에서 처리. 새 알림도 동일 batch에 참여하여 기존 갱신과 순서 역전을 막습니다. [server.cpp](https://github.com/quickshell-mirror/quickshell/blob/9b0f339b19057f4731bf3b48293307d7ef241671/src/services/notifications/server.cpp#L200)에서 새 알림은 signal 반환 후 tracked model에 삽입하므로 enqueue와 flush 시 membership 검사를 구분합니다. 기존 retention/quiet/critical 계약 유지. 동일 action 객체의 textChanged를 별도로 관측하며 제거된 action은 연결 해제합니다. 별도 타이머나 지속 캐시 없음. 완전히 동일한 property 값의 replace는 upstream이 신호를 emit하지 않으면 감지 불가능. #1571 UI press lifetime과 별도 서비스 수신 경계.

V8 실제 production 함수 회귀 3개/9 assertions 통과. Qt fixture 최종 urgency, action-only, id 재사용 regression 추가(미실행). 실제 D-Bus/Quickshell 테스트 및 런타임 알림 스택 검증 필요.

자체 리뷰 보강: 실제 0.3.2의 action textChanged, model 삽입 순서 및 property update group 확인. 신규/기존 V8 생산 함수 회귀 5개/15 assertions 통과. Qt/DBus 미실행. Upstream crash 자체의 해결을 보장하지 않습니다.

추가 검토: QML 예약 식별자 id를 fixture의 일반 property로 선언하지 않도록 notificationId와 stable JS interface를 사용합니다. 실제 Qt parser/runner는 여전히 미실행입니다.

## `PAIRED-EVIDENCE-RECOVERY` — Paired evidence recovery — actual Qt visual tree

기준 cd6e95371edb592c25500a3e45a91b89a428ec21. #1811의 3개 paired CI 로그는 실제 생산 QML을 로드했으나 fixture 오류로 중단됐다.
- [Beads](https://github.com/choru06/Marshmallow/actions/runs/48431732239/job/148759838147): pinned-test.app1 미발견. QObject 소유 관계와 시각적 childItems 관계는 다르다. QtTest의 QML findChild와 동일하게 시각적 tree에서 유일한 delegate를 찾도록 변경.
- [Ratio Frame](https://github.com/choru06/Marshmallow/actions/runs/48431732193/job/148759838028): QQuickItem의 top 이름과 QML 함수가 충돌. 구별된 이름 및 QMetaObject.invokeMethod 사용, 실패 시 중단.
- [Pin Continuity](https://github.com/choru06/Marshmallow/actions/runs/48431732214/job/148759838418): settings stub의 applications는 QtObject이므로 JS 객체로 대체할 수 없다. 기존 model의 values만 갱신.
- 새 공용 visual lookup의 누락/중복 검증은 Qt-free unit test로 추가. 실제 생산 모델·control·QTest input·PNG/MP4·timing validation은 유지한다.
- Qt 렌더링 결과는 새로운 CI에서 확인해야 한다. 기존 실패 artifact를 성공 근거로 사용하지 않는다.

## `PALETTE-SELECTION-TRANSACTION` — Palette Selection — 정확한 추천 색 선택과 저장

추천 swatch는 실제 선택값으로 즉시 전환한다. 눌림 이후 후보가 바뀌면 적용을 거부하고, 저장하는 동안 재선택/중복 쓰기/새 추천을 막는다. 저장 성공은 Config의 실제 완료 snapshot의 mode/accent/tint를 비교한 뒤에만 표시한다. 거부 및 실패는 재시도 가능. 화면을 벗어나면 진행 중인 추천 결과를 폐기한다. 기존 커버 교체 검증 및 색 추천 알고리즘은 유지한다. QML에 실패/재시도/스와치/오래된 눌림/숨김 회귀를 추가했으나 Qt 런타임은 아직 미실행.

## `PLANNING-BACKUP-FLAT-RECORD` — 일정 백업 JSONL 레코드의 구조적 파싱 상한

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 한 줄 64KiB 제한은 있으나 기존 json.loads는 이후 schema validation에 실패할 중첩 배열/객체와 과도한 키를 먼저 물질화했다. 헤더/레코드/푸터는 모두 scalar flat object이고 최대 11 fields. 단순 구조는 raw byte delimiter count로 안전성을 보수적으로 판정해 기존 C decoder 사용. 문장 속 delimiter로 판단 불가하면 표준 JSONDecoder.raw_decode로 키와 scalar 값만 읽고 구분자·종결 확인. 중첩 배열/객체와 12번째 field 전에 거절. 정수 토큰 19 digits(+ optional minus), float/NaN/중복 key 거절. 원래 유효 schema·checksum·streaming/transaction 계약 유지.

CPython 3.13.5 추출 decoder fixture: 5/5 tests, 500 seed records × ASCII/Unicode, 3000 single byte mutations, malformed and excessive field cases. 3000-depth array가 원본에서 실제 생성되는 것을 확인. 45,781-byte 4000-key invalid row Python tracemalloc peak 844,016→47,479 bytes (전체 RSS 아님). 41 paired 200 calls, 정상 11-field Unicode row p50/p95 9.711/19.712→16.407/32.723 us; escaped text 16.760/24.475→36.451/50.274 us. 정상 decode overhead는 증가하므로 성능 개선 PR이 아닌 resource-bound hardening이며, 2000개 행의 정상 p50 차이는 이 fixture에서 약 13.4–39.4ms. 최초 regex scan prototype의 escape-heavy 비용을 줄이기 위해 배제함. 전체 backup I/O/Qt/CI 미실행. CI 기존 test_planning_backup.py에 5 tests 추가.

## `PLANNING-STORAGE-GENERATION` — 일정·할 일 SQLite 저장소 세대 보존

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. TaskStore/CalendarStore는 private_path를 생성 시에만 검증하여 열린 파일 또는 부모 경로가 교체되면 retired 연결의 데이터를 계속 읽을 수 있었다. 공통 PrivateStorageIdentity를 기존 notes_store 모듈에 추가해 두 저장소의 연결/트랜잭션 시작·commit 전후 및 읽기 반환 경계에서 검증한다. 관측된 교체/권한 위반은 영구 무효화. backup export는 쓰기 전과 fsync 이후 게시 전에 확인하며 restore는 transaction 검증을 사용한다. 기존 schema 및 concurrent reader/writer 정책 유지. commit 도중 실제 변경이 발생하면 실패로 보고할 수 있으나 이미 commit된 데이터를 되돌리지 않는다. same-UID 비협조적 pathname race에 대한 원자적 보장은 아니다.

Linux CPython 3.13.5 실제 SQLite: 동일 private storage helper 및 transaction 경계 추출/간소화 fixture로 6/6 테스트(기준 stale read 재현, file/parent replacement, permission retirement, rollback, concurrent read). 전체 앱의 DB schema 및 view/export integration은 신규 test_task_storage_generation.py 5 tests(양쪽 store 포함)로 CI 등록. 전체 모듈/Qt 통합 CI 미실행. 재현: python3 -B -m unittest apps.native.tests.test_task_storage_generation

## `PLASMA-CAPABILITY-PARALLEL` — Plasma capability 병렬 조회

main 7373bd965ca6d25c1b6d30fff8d37e69c221685d. 기존에는 kglobalaccel shortcutNames와 KWin Scripting introspection을 순차로 호출했다. 서로 다른 서비스/객체의 읽기 전용 조회로, pairing 한 작업을 worker에서 실행하고 기존 caller에서 shortcut, 파일 검사, capture 조회를 진행한다. worker는 반환/오류 전에 join한다. 기존 timeout, --auto-start=no, pending 상태 순서, malformed reply 및 feature 정책을 유지한다. logout/reboot/shutdown은 동일한 서비스 파일 확인을 한 번 공유한다. 실제 동작 권한 재검증은 변경하지 않는다.

#### 로컬 비교

Python 3.13.5, 실제 bridge.py Plasma 분기 원본(1846자 UTF-16 FNV-1a 56508a07), 후보(2360자 bf52d267)와 출력/DBus/단축키/pairing/설정/캡처 함수 발췌 실행. Linux 임시 파일시스템 및 실제 subprocess로 독립 fake busctl 호출, 101쌍 교차 반복, 3회 warm-up, ms nearest-rank. 실제 KWin이 아니다. 매 호출 결과 완전 동등.

| fake busctl 지연(각각) | 기존 p50/p95/p99 | 후보 p50/p95/p99 |
| --- | --- | --- |
| 0ms | 3.075 / 3.571 / 3.733 | 2.136 / 3.297 / 3.315 |
| 20ms | 43.855 / 44.655 / 45.359 | 22.651 / 23.087 / 23.789 |

32개 성공/실패/보류/서비스 파일 유무 조합 결과 일치. barrier 동시성 검증 baseline RED → candidate GREEN. 신규 테스트는 전체 checkout에서 실행해야 하며 실제 Qt/Wayland/물리 장치와 부팅 전체 p99는 미검증.

```sh
git show 7373bd965ca6d25c1b6d30fff8d37e69c221685d:companion-shell/bridge.py > /tmp/mm-bridge-base.py
python3 -B tests/test_bridge_helpers.py
python3 -B tests/test_bridge_protocol.py
python3 -B tests/benchmark_plasma_capabilities.py --baseline /tmp/mm-bridge-base.py --candidate companion-shell/bridge.py
```

## `POINTER-CONFINEMENT-CONVEX-INTERIOR` — 포인터 confinement의 convex interior 경로

기준 main 16a4d8c568bd56edc8df0052e80f53591b2b710f. [Wayland pointer constraints](https://wayland.app/protocols/pointer-constraints-unstable-v1), [wl_region](https://wayland.freedesktop.org/docs/html/apa.html). 기존 구현은 hole/disconnected region의 첫 출구를 보존하기 위해 정확한 ordered sweep을 수행한다. 이 정책은 유지한다. 단, 두 끝점이 bounds 및 각 region의 마지막 Add rectangle 내부에 있으면 half-open 직사각형의 convexity와 last-covering operation 규칙상 모든 중간점도 허용된다. 이 경우 이벤트 Vec 생성, 2~6개 또는 그 이상의 이벤트 기록, 정렬, 세 BTreeSet 상태 갱신을 하지 않고 정확한 원래 end를 반환할 수 있다. 단순 interior motion은 0 event 기록. 나머지는 기존 sweep 그대로, input/constraint region 둘 모두 조건 충족 필요. 포인터 lock, focus, session lock, delta 유효성, 경계 반올림, region budget 변경 없음.

#1512/#1533은 native gestures/tablet 입력 경로이며 이 파일은 수정하지 않는다. 새로운 dependency나 외부 코드 없음. Rust MSRV 1.80.1 유지. 실제 입력 장치 지연 수치는 주장하지 않는다.

#### 검증
- 수학적 독립 V8 모델: 30,000 결정적 혼합 ordered region/segment 조합 중 fast path가 증명된 2265개, 27735개는 fallback. 증명된 경우 모든 operation 경계/중간점 8373개 허용 여부 검사 통과. Rust 실행으로 간주하지 않는다.
- 실제 Rust 기존 sweep과 후보를 비교하는 6×6×512=18,432 회귀 조합, 마지막 Add/hole/empty/half-open edge 직접 검사 추가. 기존 protocol tests 유지. 실제 Rust 테스트는 컴파일러 부재로 미실행.
- 재현 가능한 100,000 motion/표본, 15쌍 교대, release-mode ignored microbenchmark를 같은 Rust 파일에 추가. p50/p95 수치는 아직 없음. 새 코드의 fast path에서 sweep이 호출되지 않는 연산 구조만 확인. 전체 checkout DNS 실패, cargo/rustc, Wayland/GPU/실기기 미실행. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml convex_interior_fast_path_matches_ordered_sweep
cargo test --locked --release --manifest-path compositor/Cargo.toml benchmark_convex_interior_motion -- --ignored --nocapture
cargo test --locked --manifest-path compositor/Cargo.toml
```

## `POINTER-LEASE-PUBLICATION` — PointerPull 소유권 게시 중 재진입의 직렬화

기준 `cd6e95371edb592c25500a3e45a91b89a428ec21`. [실제 CI](https://github.com/choru06/Marshmallow/actions/runs/48476645208/job/148913729808)에서 PointerLeaseOwner::test_reentrant_hold_replacement(release)의 holding=false 관찰자 재획득이 실패했다. 이전 CI도 holding binding loop를 기록했다. leaseState의 원자적 snapshot/owner checks가 JavaScript reentry는 보호하지만, QML의 holding 및 lockedViews computed binding 자체의 재평가는 보호하지 못한다.

기존 snapshot/owner identity를 유지하고, snapshot 대입 중의 hold/unhold 요청만 FIFO로 저장한다. 해당 대입이 반환된 뒤 동기적으로 처리한다 (Qt.callLater나 프레임 지연 없음). acquisition/release 콜백 자체는 기존대로 즉시 처리되고, 기존 owner mismatch 검사와 stale token 반환은 그대로 유지된다. 같은 property notification에서 상태를 바꾸려는 호출의 효과는 그 notification이 반환된 뒤 적용된다는 의도적 내부 계약 변경이다. layout/hit target/motion/scroll lease token 정책 변경 없음. 외부 코드 이식 없음.

검증: 실제 hold/unhold/publishLease 메서드를 기존 JS fixture로 실행. Qt CI의 재진입 억제 동작을 모델링하도록 fixture 보강하고, holding/lockedViews 알림 순서 두 가지 및 views observer 교체를 추가. 기준 4/7 → 후보 7/7, 146 assertions. 실제 QtTest에 views replacement 행을 추가하고 기존 acquire/holding/release 행 유지. Qt runtime/checkout 미확보로 실제 QML binding notification 검증은 CI에 위임; 이 모델은 실제 Qt 실행을 대체하지 않는다.

## `POINTER-OUTPUT-INTERIOR-ROUTING` — 포인터 일반 이동의 출력 경로 할당 제거

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 dispatch_pointer_motion의 unconstrained 경로는 매 이벤트에 mapped-output Vec를 만들고 relative motion이면 containment 검사, 모든 출력의 clamp 및 hypot ranking을 수행합니다. 정상 출력 내부 좌표는 clamp 결과가 원래 좌표와 정확히 같고 거리 0이므로 기존 결과와 동치입니다. #1555는 constraint region, #1594는 cursor raster, #1603은 input ownership 경계로 별도입니다.

일반 좌표는 처음 발견된 정확한 clamp에서 즉시 반환. 경계의 1/1024px inset, invalid output, overlap, gap bridging, absolute/relative의 차이는 기존 fallback 유지. absolute fallback은 Vec 없이 iterator ranking, relative gap만 snapshot. 출력 목록을 프레임 사이 캐시하지 않아 hotplug/geometry 변화에 대응. 최악 gap의 첫 scan이 추가되지만 정상 motion의 allocation 및 거리 계산 제거. Rust regression 5 layouts × 15 x × 9 y × 4 current × 2 modes=5,400개 기존 경로 비교, 첫 출력 내부 1 scan/1 visit 검증 추가. Rust compiler/GPU 미설치로 실제 테스트/벤치마크 미실행; 수치화한 latency 개선 주장은 하지 않습니다.

## `POLICY-SAVE-INTENT` — Policy Stamp — 자동 잠금·자동 전원 설정의 승인

설정 저장과 실제 정책 작동을 구분한다. 저장 전 draft 표시, 저장 중 중복 쓰기를 막으면서 버튼의 포커스 대상 유지, 승인된 쓰기와 실제 saved 값이 일치해야 성공. 화면을 벗어나면 미저장 draft 및 이전 알림 폐기. 누르는 동안 관측/후보/정책 객체 변경 시 이전 입력 무효화. 기존 정책 엔진 유지. JS 격리 828개 단언 통과, QML 키 입력 및 저장 회귀 추가. Qt 실행 미완료.

## `POPUP-READING-BURST` — Popup reading continuity across delivery bursts

기준 `ea85ec5a15775cec6fbdb750ffbe4d824bf0d967`. 기존 ToastStack은 첫 anchor가 동일 이벤트 루프 안에서 삭제되면 중간 layout의 좌표를 다시 읽었다. prepend/expire/replace가 연속되는 동안 기존 독서 위치가 이미 변경된 상태라 이후 살아남은 알림도 움직일 수 있다.

첫 model 변경 전 원래 viewport 안에 교차하는 모든 card key 및 offset을 스냅샷으로 유지한다. coalescer에서 최종 살아남은 원래 후보를 선택하고 기존 clamp를 적용한다. 맨 위/직접 스크롤/숨김에서는 기존처럼 고정하지 않는다. 새 타이머·애니메이션·렌더 노드 없음.

검증: V8에서 원격 JS 테스트 본문 RED 1 → GREEN 6/6, 1005048 assertions. 실제 Qt fixture에서 중간 Column.forceLayout 후 첫 anchor 삭제를 재현하는 회귀 추가. Qt 및 CI 미실행.

## `PORE-MATERIAL-COEFFICIENTS` — 미세 기공의 고정 material-space 계수 재사용

기준 `e60c94c1b8360dc230b7b76b3038a2bd58fc63e9`. MaterialDecoration.qml의 marshmallow grain paint는 네 방향 Edge.porePlan을 호출한다. 기존 porePlan은 실제 크기와 무관한 역진 이진 소수, 해시, jitter, depth/width/height/softness를 반복 계산했다. 기존 MIT 프로젝트의 CrystalFinish.js seedValue 방식과 비교: 크기별 전체 geometry cache는 필요 없고, 동일 side/index coefficient만 재사용하면 충분하다.

4 sides × 18 seeds = 최대 72개 coefficient objects를 처음 사용 시 저장. band-dependent depth와 along은 기존과 동일한 연산 순서로 매번 계산; 외부에 반환되는 geometry는 새 object/array로 생성해 반환값 변형이 내부 cache에 영향을 주지 않는다. density/quality/resize와 기존 픽셀 위치·재질 유지. invalid/empty 입력은 seed를 만들지 않는다. 새 외부 코드·의존성·라이선스 없음.

#### 검증

Node v22.16.0/V8 12.4.254.21-node.26, 실제 repository qml_js_loader와 source/test 원본의 Git blob 동일 확인. `node --test tests/test_edge_detail.js`: 기준 7/8 (추가 regression에서 Math.imul 2916 calls != 144), 후보 8/8, 0 failures. cold full 72 seeds × 2 calls; 반복 resize/band/quality에서 추가 hash work 0; 반환 geometry mutation isolation 검증. candidate source `7aeb0feffe6a313c3a1392366e38cfd5508ba74d`, tests `8d2b3fd93eb9e5d34fac8d1eb47c7acfe928a8f9`.

12,000 deterministic plans (length 0..3000, radius 0..100, band 4..10, all 4 sides and both quality modes); JSON exact parity. Separate vm contexts; 31 paired samples, 3 warmups, alternating order, 12,000 calls per batch, perf_hooks.performance.now(), sum of all fields checked. p50/p95 ms: 70.163/91.335 → 51.912/63.340. Median -26.0%; ~1.35×. Initial V8 Function harness (36,000 calls/batch) 365/416→196/239ms, but actual Node vm results are the primary evidence. No Qt/frame/GPU speed claim.

Raw Node samples (ms):
- baseline: 65.882,65.31,63.87,68.161,64.474,65.492,63.79,78.708,69.413,70.163,65.779,73.109,72.53,104.809,71.204,74.738,72.084,68.964,69.71,69.648,68.431,72.415,76.373,81.287,78.75,73.7,69.946,84.884,80.352,91.335,65.689
- candidate: 61.047,81.275,48.729,48.526,48.957,53.727,49.466,50.141,54.647,51.559,51.067,48.63,50.319,63.34,57.971,51.912,48.483,54.529,58.06,50.422,51.755,53.728,60.805,53.957,50.46,51.256,55.365,48.511,60.341,61.608,60.976

Actual Qt material paint/whole repository tests not run locally; CI needed. Draft.

## `PRESS-SURFACE-BOUNDARY` — Press Boundary — 공유 버튼 표면의 생명주기

숨김/비활성/최소화에서 의미 입력과 페인트를 분리하고 pressure·hover·color의 기존 writer를 즉시 정착시킨다. PointerPull의 usable/available을 같은 실제 창 표시 조건에 연결해 가려진 입력의 scroll lock·rebound를 해제한다. 고대비·투명도 줄이기·단순 그래픽에서는 촉각 rim 및 opt-in ripple의 장식만 제거한다. 클릭/키보드 및 허용된 공간 모션, 기존 색/재질 토큰은 유지한다. 별도 clock/timer/shader 없음. 기존 Qt 실제 release/숨김 복귀 및 접근성 정책 전환 테스트 추가, 로컬 Qt 미실행.

## `QML-FIXTURE-CONTRACT-RECOVERY` — Qt 회귀 테스트 fixture의 현재 런타임 계약 복원

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. [실패한 Qt job](https://github.com/choru06/Marshmallow/actions/runs/48297535075/job/148280802880)의 반복 오류는 실제 UI 변경 이전에 fixture가 생산 코드와 다른 계약을 가진 데서 시작한다.

- NotifyCenter의 신규 transientChanged 구독을 기존 대역이 노출하지 않아 전체 알림 도착 경로가 중단된다. 일반/일회성 알림 모두 같은 안정된 proxy를 사용하며 실제 transientFlagChanged signal과 setter를 노출한다. 기존 알림 상태 검사를 보존하고 양방향 변화·signal 회귀를 추가한다.
- notifications의 reserved-name getter는 computed key로 표현한다.
- #1666 병합에서 유실된 queuedHabitGoal fixture 및 reset을 복원한다. 기존 목표 단독/복합 변경 테스트를 그대로 실행할 수 있게 한다.
- 설정 history의 readonly projection에 쓰지 않고 Config.clearThemeUndo를 사용한다. assertion으로 전체 history owner 초기화를 확인한다.

제품 코드 변경 없음. V8에서 실제 fixture 소스/표현 추출 RED 3 → GREEN 3/3. Qt runner는 현재 컨테이너에 없어 CI에서 실제 실행해야 한다. 다른 CI 차단을 담당하는 #1717, #1719, #1723과 별도 범위이다.

## `QMP-ELAPSED-FRAMING` — QMP 송수신 elapsed deadline과 선형 프레이밍

기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 blocking sendall/recv timeout은 suspend 중 정지한 상대 대기 이후 커널 송신을 수행할 수 있다. 단독 소유 소켓을 nonblocking으로 전환; EAGAIN 시 최대 250ms poll 및 elapsed deadline 재검증 후 진행; partial send는 남은 바이트만 쓰며 deadline/오류 시 기존 action의 close/no-retry 정책 유지. clock check와 syscall 사이의 원자적 보장이나 이미 전송된 명령 취소는 아님. 또한 이미 검사한 prefix를 다시 탐색하지 않고 bytearray slice의 추가 bytes 복사를 제거한다. 64KiB frame, 128 event, UTF-8/JSON/ID/command 계약 불변.

CPython 3.13.5, 전체 qmp.py 원본/후보 FNV-1a UTF-16 0c47f2be/a16882b4, CompatError는 실제 core.py와 같은 ValueError subclass만 fixture로 제공. 신규 4 테스트: baseline 2 실패(33,652,748 검사 바이트 및 mock late send), 후보 4/4 통과. 실제 Unix socketpair 교환 및 timeout, fragment/coalesced/정확 한도, partial send+elapsed mock. 64KiB fixture, 교대 9/30/30쌍, p50 ms:
- 1 byte 56.630→33.505
- 64 bytes 1.029→0.676
- 4096 bytes 0.112→0.105
합성 recv fragmentation이며 실제 QEMU throughput/절전 아님. CI compat 전체 discovery.
```sh
python3 -B -m unittest apps.compat.tests.test_qmp_transport_boundary
git show a71d92b0f9588771014f91f1316386182dcb86b1:apps/compat/qmp.py >/tmp/mm-qmp-base.py
python3 -B apps/compat/tests/benchmark_qmp_framing.py --baseline /tmp/mm-qmp-base.py --candidate apps/compat/qmp.py
```

추가 회귀 검증: 기존 deadline 5 및 response contract 5 테스트를 실제 소켓 fixture에서 실행. 첫 실행에서 만료 응답을 읽지 않고 닫을 때 정상적으로 발생 가능한 peer ECONNRESET을 기존 fixture가 실패로 간주하는 2건 발견. 의도적으로 만료시킨 응답에서만 BrokenPipe/ConnectionReset 허용, 명령 목록 및 폐기/재시도 금지 검증 그대로 유지. 조정 후 10/10 통과. 실제 AF_UNIX socket send queue 8128 bytes 포화 상태에서 5회 50.36–51.47ms 내 종료, 상대가 받은 데이터는 기존 filler뿐(추가 command byte 0). 이 상황을 신규 다섯 번째 테스트로 추가, 신규 5/5 통과. 총 15 tests (추출 모듈/로컬 fixture), 전체 CI는 대기.

## `RECENT-OPEN-OWNERSHIP` — Recent Open Ownership

최근 파일 카드와 런처는 선택한 기록의 ID를 helper에 전달하지만 응답에서 일반 file URI만 검사했다. 서로 다른 파일 경로 또는 폴더가 돌아오더라도 외부 앱을 열 수 있었다. 또한 BridgeProcess.running이 false가 되는 알림은 finished 이전에 전달되므로 새 요청이 기존 요청의 kind/generation/recordId를 덮어쓸 수 있었다.

- Python pathlib.Path.as_uri()와 동일한 UTF-8 percent encoding을 선택 경로에서 계산하고 전체 URI를 비교한다. 한글, 결합 문자, 공백, %, #, Linux의 대소문자를 보존한다. 비정규 인코딩 또는 다른 경로는 거부한다.
- 각 경로의 operation은 helper 종료 후 응답을 처리할 때까지 유지한다. 요청 종류와 세대, recordId 또는 선택 row/path는 하나의 snapshot에 속한다. 런처는 선택한 row object와 필드도 재확인한다.
- 실제 외부 앱 열기 성공을 주장하지 않는다. 파일 시스템의 TOCTOU 또는 symlink 자체의 lifetime은 이 UI 경계의 해결 범위가 아니다.
- Node regression 및 Qt 카드/런처의 잘못된 URI와 정상 인코딩 regression을 추가했다. 실제 Wayland 런타임 검증은 CI에서 수행해야 한다.

## `RECENT-PROVIDER-PUBLICATION` — 최근 파일 권한 관측의 게시 경계

기준 main 8c1df618aee53ad01af8330087ff28e29db6db86. read_bookmarks는 XML 파싱 직후 provider inode를 재검사하지만, 그 후 목록 순위 계산·대상 lstat/access 중 기록 변경/삭제/비공개 전환이 가능했다. 새 공통 snapshot은 실제로 읽고 검증한 provider signature를 전달하고, 목록/검색은 bounded 결과 수집 직후, 선택 동작은 실제 선택 행이 생성된 직후 한 번 더 확인한다. 마지막 검사는 외부 provider 변경과 IPC dispatch를 원자적으로 묶는 락은 아니다. #1298은 긴 미리보기 렌더 이후 검사를 별도로 추가하고 있으며, 이 PR은 그 이전의 공통 관측 및 목록/검색/속성/선택 경계를 보완한다.

로컬 Linux의 main/candidate 동일 함수 추출본에서 실제 임시 XBEL/파일로 3 tests 실행. rewrite/atomic replace/remove × 7 동작=21개 baseline 실패, candidate 3 tests 전체 통과. 1000개 파일/21쌍 warm 파일시스템 A/B: 목록 10.356→10.215 ms, 20번째 선택 10.325→10.272 ms, 검색 11.189→11.289 ms(중앙값, 차이는 측정 변동 범위로 성능 개선 주장 없음). Path.lstat 호출은 provider 1→2, 대상 20→20으로 제한. 기존 파일/검색 결과 동등성 확인. 파일 매니저 호출 자체는 mock으로 검사했다.

```sh
python3 -B tests/test_recent_files.py
git show 8c1df618aee53ad01af8330087ff28e29db6db86:companion-shell/recent_files.py > /tmp/mm-recent-baseline.py
python3 -B tests/benchmark_recent_publication.py --baseline /tmp/mm-recent-baseline.py --candidate companion-shell/recent_files.py
```
#### Wave 4B 통합 검증 (2026-12-09)

HEAD #1298의 미리보기 렌더 전후 provider 재검사를 보존하면서 #1366의 공통 snapshot·목록·검색·속성·선택 직전 세대 검사를 합쳤다. Qt 6.12.1 환경의 Pillow와 임시 Poppler 실행 파일·공유 라이브러리를 사용한 전체 최근 파일 검사는 57개 통과, 0개 실패, 0개 skipped였다. 시스템 패키지 설치 권한 없이 apt 패키지를 임시 경로에 추출해 검사했으며 실행 후 삭제했다. 기본 시스템 python3 실행은 이미지/PDF 의존성 부재로 8개 skipped, 기존 Qt 가상환경만 사용하면 Poppler 부재로 1개 skipped였다. Python 3.9 문법 검사도 통과했다.

동일 파일 1,000개, HEAD 56349e92와 통합 후보 21쌍 warm A/B의 p50: 목록 7.371→7.580 ms, 20번째 선택 7.781→7.799 ms, 검색 8.131→8.160 ms. 결과 동등성과 대상 lstat 20회 유지를 확인했고 provider lstat만 1→2회로 증가했다. 보안을 위한 게시 경계 검사이며 성능 향상은 주장하지 않는다. 파일 매니저 IPC는 mock 검증이며 실제 Wayland/파일 매니저와 외부 provider 변경의 원자성은 미검증이다.


통합 범위 밖 인계: 전체 Node 검사는 1,006개 통과·12개 실패였다. 실패 파일은 `tests/test_app_lab_transport.js`(8), `tests/test_audio_device_state.js`(1), `tests/test_pairing_recovery.js`(1), `tests/test_profile_launch_queue.js`(2)이며 본 작업에서 수정하지 않았다. AppLab fixture의 deadline 본문 탐색, audio fixture의 selectionGate 누락, pairing fixture의 함수 추출 실패를 별도 소유자가 확인해야 한다. 새 JS 검사는 기존 `.github/workflows/check.yml`의 `tests/test_*.js` glob에 포함되어 CI coverage 2개 검사 모두 통과했다. 추가 Python 경로·네이티브 녹화·화면 액션·독립 모니터·설치·세션 도구 8개 파일은 총 154개 통과했다.


Qt 6.12.1 통합 범위 검사는 controls 138 + focus_scroll 29 + idle_inhibit_lifecycle 9 + island 49 + recording_state 20 = 245개 통과, 실패·경고 0개였다. 소유 QML 14개 파일의 qmlformat 문법 파싱도 통과했다. 전체 QML 검사는 99개 suite 중 96개 통과·3개 실패였으며, QtTest 집계는 2,224개 통과·2개 실패였다. 실패 suite는 `components`(animationsEnabled 없는 fixture), `settings`(Config/PressSurface 바인딩 루프 경고), `tool_controls`(선택 팝업 포커스)로 모두 소유 범위 밖이다. Virtual Keyboard 미설치로 `ime_composition`은 runner에서 건너뛰었으며 통과 증거에 포함하지 않는다. 따라서 전체 저장소 GREEN이나 전체 QML 경고 0건을 주장하지 않는다.


`components`·`settings`·`tool_controls` 3개 suite를 별도로 재실행해도 같은 실패/경고가 모두 재현됐다(86개 통과, 2개 테스트 실패, 경고로 실패한 suite 1개). 해당 파일들은 소유 범위 밖이므로 수정하지 않았다.

##### 통합 파일 목록

아래 35개 파일만 이 worker의 저장소 수정 범위다. HEAD에 이미 있는 `tests/test_input_check_coverage.js`는 수정 없이 함께 실행했다.

- 수정한 셸 소스(13): `companion-shell/BridgeProcess.qml`, `companion-shell/DisplayIdentifyState.qml`, `companion-shell/FocusGeometry.js`, `companion-shell/InputCheckCard.qml`, `companion-shell/InputCheckLogic.js`, `companion-shell/Island.qml`, `companion-shell/RecordingState.qml`, `companion-shell/ScreenShell.qml`, `companion-shell/Windows.qml`, `companion-shell/recent_files.py`, `companion-shell/shell.qml`, `companion-shell/standalone/IdleInhibitState.qml`, `companion-shell/standalone/StandaloneLogic.js`.
- 수정한 Rust 파일(3): `companion-shell/standalone/rust/Cargo.lock`, `companion-shell/standalone/rust/Cargo.toml`, `companion-shell/standalone/rust/src/main.rs`.
- 수정한 회귀 검사(9): `tests/qml/tst_controls.qml`, `tests/qml/tst_focus_scroll.qml`, `tests/qml/tst_island.qml`, `tests/qml/tst_recording_state.qml`, `tests/test_bridge_process.py`, `tests/test_focus_geometry.js`, `tests/test_input_check.js`, `tests/test_recent_files.py`, `tests/test_standalone_logic.js`.
- 새 Rust 모듈(1): `companion-shell/standalone/rust/src/record_output.rs`.
- 새 문서(2): `docs/research/DAEMON-BOUNDED-RECORD-OUTPUT.ko.md`, `docs/research/RECENT-PROVIDER-PUBLICATION.ko.md`.
- 새 회귀 검사·벤치마크(7): `tests/benchmark_recent_publication.py`, `tests/qml/tst_idle_inhibit_lifecycle.qml`, `tests/test_bridge_terminal_ownership.js`, `tests/test_display_identify_identity.js`, `tests/test_idle_inhibit_lifecycle.js`, `tests/test_recording_start_lifecycle.js`, `tests/test_workspace_presentation.js`.

## `ROLE-OPTICS-EVIDENCE` — 부위별 광학 렌더 증거

기존 Atelier paired fixture는 전역 광택과 레시피 적용은 검사하지만 surfaceOptics의 역할별 실제 렌더 차이는 직접 검증하지 않았다. 기존 CI 아티팩트 #1828 (run 48435281253)는 세 시나리오 PNG 및 빈 binding_errors를 보존했지만 baseline/candidate의 기존 장면 PNG가 동일했다. 새 기능의 픽셀 비교를 대신할 수 없다.

새 독립 fixture는 실제 Config와 MaterialSurface 네 개를 같은 푸딩 재질 및 고정된 위치/크기로 렌더링한다. 밝은 화면, 어두운 화면, 고대비+투명도 감소 각각에서 네 역할의 광택/질감 중 하나를 명시적 0으로 조정하고 다시 상속(-1)으로 복원한다. 저장은 각 수정당 정확히 1회이며 전역 65/75 값은 유지한다. 실제 Canvas의 gloss/texture를 읽고 역할별 RGBA crop의 픽셀 차이를 센다. 일반 정책에서는 고른 영역만 달라지고 다른 세 영역은 같아야 한다. 고대비에서는 마감 raster가 요청되지 않아야 하며 모든 crop이 동일해야 한다. 복원 후 전체 역할 영역이 초기값과 정확히 일치해야 한다.

기존 CI의 별도 baseline/candidate checkout으로 실행하고 역할별 PNG, paint notification 수, readback 및 8회 timing 분포를 보존한다. 렌더 안정화를 위한 대기는 timing에 포함하지 않으며 이는 Qt software offscreen readback, GPU/frame latency가 아니다. 표본 8개이므로 tail 값은 탐색적 지표다. 실제 초기 artifact와 새 fixture CI는 구별한다. 새 fixture의 Qt 실행 결과는 PR CI 확인 전 미검증이다.

재현: `python tests/render_role_optics.py --repo . --candidate --output-dir /tmp/role-optics` (기존 Atelier fixture와 동일 PySide6-Essentials 및 qml_fixtures 환경).

## `SAVED-WIFI-ACTIVATION-SIGNAL` — Saved Wi-Fi activation event hint

Base 8c1df618aee53ad01af8330087ff28e29db6db86. Saved profile activation polls State every 250ms. Subscribe to the returned active-connection path, unique NetworkManager sender, exact StateChanged signal after ActivateConnection and before fresh explicit Properties.Get. Terminal hint is not authorization: re-read State and confirm original profile active. Limit to one early read per request; ignore nonterminal/malformed events and cap consumed events at 16; disable optional stream on error/burst. Retain bounded polling when no signal, registration unsupported/slow or stream ends. Existing request deadline, no repeat ActivateConnection, profile resolution, owner guard, and final network refresh remain. Explicit Get avoids an otherwise potentially stale proxy cache.

Private D-Bus regression: actual mock service, 20ms transition after first State read, compare no subscription vs exact signal (4 paired samples after warmup); verify false terminal hint cannot authorize and missing signal converges via polling. Existing saved-profile activation tests run unchanged. No local Rust toolchain; CI not yet run. Fixture timing is not actual hardware connection latency. Reproduce via cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml private_bus_saved_wifi_activation_signal_and_poll_fallback -- --ignored --nocapture. NetworkManager StateChanged API: https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.Connection.Active.html

## `SCOPED-SEARCH-PLAN` — 범위 파일 검색의 실제 순회 비용 감소

기준 main 412f2dc75b70b2ef74c4005d24b4264327a69117. 명시적으로 선택한 폴더의 검색은 메타데이터만 사용하며, 기존 BFS에서 항목마다 상대 Path 생성과 한글 초성 쿼리 분류가 반복됐다. 디렉터리 체인의 검증된 이름으로 상대 경로 접두사를 한 번 준비하고, 각 검색의 불변 쿼리 계획을 재사용한다. 최근 파일 XBEL 검색도 동일한 계획을 사용한다. 기존 파일명/stem/접두/부분/폴더/초성 순위, 정렬, 원문 경로, 전체 경로 검증, O_NOFOLLOW 및 inode 확인, 다른 파일시스템·심볼릭 링크·숨김·특수 파일 제외, 4096항목/3초/40행 제한 유지. 선택/미리보기 및 파일 읽기 계약은 변경하지 않는다.

#### 측정

Linux, CPython 3.13.5. 실제 main favorite_folders.py와 candidate 전문(원본 Git blob da9489c15d44478f4ec6a2be0eb370f96fcfc1fa, 수정 blob 6b43d24dfc3036947be82f8122c7320bb67a760c), recent_files.py의 실제 순위 함수 발췌(UTF-16 FNV-1a 69c351d6→95b52e35), 동일 임시 파일시스템 3840개 파일, 80개 디렉터리, 추가 숨김/링크/FIFO. 각 쿼리 동일 조건 101회 교차, 워밍된 프로세스/파일시스템. 단위 ms, nearest-rank. 원격 전체 checkout이 아니라 격리 소스 실행이다.

| 검색어 | p50 기존→개선 | p95 기존→개선 | p99 기존→개선 |
| --- | ---: | ---: | ---: |
| missing | 84.507→44.345 | 90.694→48.463 | 96.910→50.488 |
| ㅅㅅ ㅍㅇ | 102.360→53.769 | 120.471→69.250 | 135.431→82.567 |
| assets 모델 | 83.705→44.230 | 96.664→53.999 | 116.159→62.472 |
| ext:blend | 37.103→36.958 | 40.334→39.161 | 41.570→40.234 |

17개 실제 파일 검색 응답 전체 일치, 순위 2880개 비교 일치. 원본 테스트 Git blob daebb2de4e2de7c01750fa231a59005e00983b18와 동일. 신규 2개 회귀 포함 원본 10통과/2오류(계획 함수 없음)→후보 12/12. 최근 XBEL 전체 테스트 및 UI 미실행. XBEL에서의 속도 향상은 별도 측정되지 않았고, cold boot/스토리지 캐시 초기화/사용자 입력 및 화면 지연은 포함하지 않는다. 확장자 전용 검색은 사실상 동등.

#### 재현

```sh
python3 -B tests/test_folder_search.py
python3 -B tests/test_recent_files.py
python3 -B tests/benchmark_scoped_search.py --baseline ../mm-baseline --candidate .
```

#841은 최근 파일 방문 시각/iterator/stem의 다른 최적화이며 #848은 XBEL 읽기 크기 힌트다. 두 PR과 recent_files.py 통합 시 충돌 확인 필요. 전체 시스템 100배 목표 달성의 증거가 아니다.

## `SECONDARY-FRAME-RECOVERY` — 다중 출력 프레임 복구 및 주사율 계약

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. #927의 올림 주기 계약이 다중 출력 통합 이후 primary와 KMS 완료 경로에서 다시 floor/무검증 나눗셈으로 돌아왔습니다. #542의 독립 demand clock, #1451 보조 출력 입력 권한, #1461 커서 캐시는 유지합니다. [wp_presentation](https://wayland.app/protocols/presentation-time) refresh의 ns/Unknown 계약과 [Smithay Refresh](https://docs.rs/smithay/0.7.0/smithay/wayland/presentation/enum.Refresh.html)를 참고. 동일 interval_for를 모든 경로에서 호출합니다.

가상 secondary render 오류가 KMS fatal 경로를 호출해 primary까지 종료하던 분기를 분리합니다. 실제 KMS 실패는 기존 fail-closed, non-KMS는 해당 출력 damage reset + dirty retry, 잠금 확인은 실제 성공 후에만. 중단 중 출력 렌더 금지. 추가 타이머/의존성 없음.

V8 산술 모델: 1~1,000,000 mHz의 ceil 경계 1,000,000건 불일치 0. 59.94Hz 16,683,350→16,683,351ns, 144Hz 6,944,444→6,944,445ns; 0/음수는 Unknown. 이는 주기 산식 검증이지 실제 프레임 지연 측정이 아닙니다. 기존 TestServer socketpair에 secondary mode 제거/복원 및 lock 확인 회귀, multi_output 실제 Wayland 클라이언트 144Hz refresh assertion 추가. 로컬 cargo/rustc 및 GitHub DNS 부재로 Rust 컴파일/테스트 실행 불가. 기존 compositor CI에서 검증 필요. GPU·KMS 장애 주입, 장기 실패 재시도 부하 및 실기기 p95/p99 미측정.

#### 자체 리뷰 보강

Smithay 0.7 [presentation 구현](https://docs.rs/smithay/0.7.0/src/smithay/wayland/presentation/mod.rs.html#278)은 ns를 u32로 변환합니다. 232 mHz 이하처럼 period가 wire 필드에 담기지 않는 경우 Unknown으로 처리하여 wrap을 방지합니다. 233 mHz 경계, 정상/고주사율, 음수·0·모드 부재 단위 회귀를 추가했습니다. 실패/중단된 보조 출력에 불필요한 frame timer를 예약하지 않도록 scheduler도 동일 조건을 사용합니다. Rust 실행은 여전히 미확인입니다.

## `SEMANTIC-SELECTION-CONTROLS` — 공통 키보드·컨트롤러 선택 계약

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. TouchButton은 기존 SemanticKeys를 사용하지만 ListRow는 Return/Enter만, Segmented는 별도 Return/Enter 처리만 제공한다. Qt.Key_Select의 공통 컨트롤러 계약을 설정 행과 선택 그룹에도 적용한다. 방향키/Home/End/Space/수정 키의 기존 정책 유지, autoRepeat 및 release 소비를 동일하게 처리한다. 새 입력 handler 종류/타이머/렌더링 없음.

생산 QML 핸들러 본문 및 기존 SemanticKeys 실제 JS로 V8 기준 1/2 → 후보 2/2, 1286 assertions. 독립 Qt fixture의 Select/Return/Enter 및 radio 방향키 회귀 추가. #1685의 ListRow 모션 변경과 별도 hunk이나 통합 시 확인 필요. Qt/CI 미실행.

## `SESSION-DIAGNOSTICS-BOUNDED-QUERY` — 세션 진단의 D-Bus 응답 경계

기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 query는 subprocess.run(capture_output=True)로 stdout/stderr를 무제한 수집하며 deadline은 suspend를 제외한 monotonic clock이고 JSON 파싱 이후 재검증이 없었다. 진단 전용 stdout 256KiB 제한, stderr 폐기, BOOTTIME 공통/개별 deadline, 250ms 상대 wait, 200ms bounded reap, UTF-8 및 JSON 중첩 32단계와 중복 key 거절을 적용. --auto-start=no 유지, 독립 서비스 관측/기존 응답 형태 유지. #1419의 공통 bridge 코드와 충돌하지 않도록 독립 diagnostic 경로만 변경. 실제 D-state 종료나 spawn 자체의 hard deadline을 보장하는 것은 아니다.

CPython 3.13.5 Linux: 독립 query/capture 함수 6/6 테스트 통과. 실제 Python child stdout 정확한 한도 및 초과, 1MiB stderr 폐기, nonzero/EOF 전후 timeout, FD 회수; mock clock/정체 reap; 3000 nesting, 중복 key와 escaped string. 초기 fixture에서 Python 3.13 JSON이 3000 nesting을 수락해 명시적 lexical depth 제한을 추가했다. 실제 dbus-run-session의 busctl NameHasOwner 존재/부재 각각 정상 응답 true/false. 임시 bus는 현재 root container에서 실행했고 Wayland/실제 fcitx/portal은 미검증. 기존 test_session_diagnostics.py에서 transport mock seam을 이동하고 새 tests 추가. 전체 checkout/CI 미검증.

재현: python3 -B tests/test_session_diagnostics.py

## `SESSION-PIDFD-REGISTRATION-FALLBACK` — Session supervisor: recover from pidfd registration failure

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. SIGCHLD가 차단된 환경에서 supervisor는 pidfd를 열고 selector에 등록하여 polling을 끈다. pidfd open 성공 뒤 selector.register OSError는 기존 코드에서 finally의 terminate로 이어져 건강한 compositor를 종료할 수 있었다. startup guard의 기존 fallback 방식과 맞춰 등록 실패 시 fd를 닫고 이미 마련된 200ms bounded child.poll()을 유지한다. 정상 pidfd/signal 경로의 idle polling은 추가하지 않으며 child signal mask, IPC, SIGKILL 금지 정책을 유지한다.

검증: 로컬 production base hash c4d0ee8f19a47987d8a575d572135f7dc1e8e62f 일치. 실제 Linux pidfd, SIGCHLD mask, subprocess, selector를 사용하고 register에만 OSError를 주입. main에서 OSError 재현, 후보 48a5029c5f5a4e6d01e85eb373b13f5257aecd50에서 child 정상 exit 7, polling 0–0.2s, fd closure, mask 보존, socket directory cleanup 모두 PASS. Python 3.9 grammar PASS. 같은 시나리오를 기존 CI test_session_supervisor.py에 추가. 전체 repository/Wayland compositor 실행은 미검증.

```sh
python -B tests/test_session_supervisor.py
```

## `SETTINGS-SAFE-OWN-COPY` — 설정 스냅샷 복제 비용 감소

기준 4b3b9bbfd13fa006c166804aba5b97acb65d2b2f. #1407의 task 배열 공유 정책을 유지합니다. 일반 JSON 키는 할당으로 생성하고, 상속된 키(예: __proto__, constructor, toString, 사용자 정의 setter/읽기 전용 속성)는 기존 defineProperty를 사용합니다. 대상은 새 ordinary object이므로 키 순서 및 own enumerable writable configurable descriptor 유지. 배열 map, 중첩 복제, task identity, 정규화, 저장 및 개인정보 계약 불변.

#### 로컬 근거
원격 전체 SettingsSchema.js와 세 의존 모듈을 V8 함수 평가기로 실행했습니다. FNV-1a UTF-16 원문 3407516d → 3cda6ea7. 3000 seeded 입력에서 clone/copyOptions 값과 키 순서 비교, descriptor 및 상속 setter 검증, 기존 test_settings_schema.js 604 카운트 통과. 전체 9053 assertion 호출. 실제 Node VM/QML 통합 실행은 아직 대기입니다.

100 tasks + 8개 정규화 프로필의 warm CPU ms/op. 101 교차 AB/BA 표본, 4회 warm-up pair; 100회 복제/20회 편집 batch의 평균, Date.now 1ms 해상도. 동일 결과.

| 구간 | 기준 p50/p95/p99 | 개선 p50/p95/p99 |
|---|---|---|
| clone | 0.62 / 0.66 / 0.67 | 0.29 / 0.31 / 0.35 |
| copyOptions | 0.44 / 0.48 / 0.53 | 0.21 / 0.23 / 0.26 |
| copy + normalize | 1.50 / 1.90 / 2.15 | 1.25 / 1.55 / 1.85 |

재현: node tests/benchmark_settings_clone.js BASELINE CANDIDATE (실제 Git revision 전체 모듈/고해상도 raw batch 결과). 전체 설정 저장/fsync/Qt 렌더링 및 cold start 측정과 구분합니다. CI 대기.

## `SETTINGS-SNAPSHOT-PINNED-READ` — 설정 스냅샷의 inode 선검증

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. _read는 읽기용 open 후 type/owner/permissions/size를 확인하여 실제 FIFO 등 특수 파일을 먼저 열었다. O_PATH|O_NOFOLLOW로 먼저 pin, regular/uid/mode/size 확인 후 /proc/self/fd에서 동일 inode만 읽기용 reopen. 전후 stamp 및 이름 검사 유지. 추가 open/fstat 비용을 감수하여 장치 open side effect를 예방. 커널 I/O 자체의 hard deadline 또는 비협조적 pathname CAS를 보장하지 않음.

Linux CPython 3.13.5 전체 _read 추출본 FNV 원본 596ea6ca/후보 63916359. 4/4 로컬 테스트: FIFO/directory/symlink 일반 read open 시도 각각 1→0, 실제 rename 사이 pinned inode 확인 및 결과 거절, 정확 4MiB와 권한 정책, reopen 실패 시 FD 정리. 실제 장치 노드를 열지 않았으며 전체 CLI/CI 미실행. 기존 test_settings_snapshots.py에 신규 테스트 4개 추가.

## `SETTINGS-WRITE-HANDOFF` — Settings Write Handoff

Config의 기존 queuedOptions → pendingOptions 전환은 pendingOptionsChanged 및 다른 동기 QML 알림 뒤에도 기존 queued metadata를 읽고 무조건 queuedOptions를 지웠다. 완료 중 pendingOptions를 null로 바꾸면 후속 FileView 요청이 기존 완료 콜백 안에서 시작해 기존 metadata 초기화와 충돌할 수 있었다.

- handoff entry를 모든 notifying property 변경 전에 스냅샷으로 캡처. queuedOptions identity가 같을 때만 비운다. pending/queued metadata는 해당 slot에 옵션이 있을 때만 유효하다.
- non-notifying phase gate로 queue 구성, handoff, 성공/실패 종료를 구분. 후속 정상 편집은 queue에 남고 실제 FileView 시작은 콜백 종료 이후 수행한다.
- 실패 rollback 중 아직 durable base가 복구되지 않은 재진입은 false 반환. 실패 terminal signal에서 명시적으로 재시도하면 durable options에서 합성하며 실패한 queued 설정을 다시 살리지 않는다.
- 파일 시작 예외는 현재 pending 소유권일 때 기존 실패 복구로 연결. 기존 identical-retry cache reload, settings/motion/theme history, optimistic UI 유지.
- Node 테스트는 실제 QML 함수 본문을 vm에서 동기 알림 stub으로 실행한다. Qt 통합 회귀도 추가했지만 native 실행은 CI 필요.

## `SHELL-BUS-IPC-BOUNDS` — 셸 D-Bus IPC 과부하 및 장애 복구

기준: main `883e71e6f5758ac09d5a8631bea5a609cc133e40`. `org.marshmallow.Shell`의 일곱 메서드는 기존에 호출당 독립 스레드와 `qs ipc` 프로세스를 만들고 결과를 확인하지 않았습니다. 연속 호출 또는 응답하지 않는 셸에서 스레드·프로세스가 누적될 수 있고, 서로 다른 호출 순서로 실행될 수 있습니다. 내부 QML 직접 호출 경로가 아니라 D-Bus 호환 경로의 결함입니다.

#### 변경 계약

- 하나의 상주 워커, 하나의 직접 자식 프로세스, 대기 슬롯 최대 8개. 워커가 받은 순서대로 실행하며 동시 D-Bus 호출의 도착 순서 자체를 보장하지는 않습니다.
- 대기 및 실행 공용 기한 3초. 실행 전에 기한이 끝난 요청은 시작하지 않습니다. 실행 중 기한이 끝나면 직접 자식을 종료·회수합니다. 커널에서 중단 불가능한 작업, 직접 자식이 별도 생성한 프로세스, 이미 전달된 QML 동작의 취소까지 보장하지 않습니다.
- 가득 찬 큐는 `org.freedesktop.DBus.Error.LimitsExceeded`, 실행 실패·시간 초과는 `org.freedesktop.DBus.Error.Failed`를 반환합니다. 성공 응답은 기존처럼 빈 본문이지만 이제 CLI 성공 종료를 기다립니다. 실제 화면 표시 또는 잠금 완료를 의미하지 않습니다. 불확실한 토글을 자동 재시도하지 마세요.
- 서비스·객체·메서드 이름과 allowlist, canonical shell.qml 경로, 기존 QML/UI와 직접 잠금 경로는 변경하지 않습니다. D-Bus 잠금 호출도 동일한 큐와 과부하 정책을 적용합니다.
- 정상 호출에서도 직렬화 및 최대 약 10ms의 종료 감지 간격이 추가될 수 있습니다. 이 변경은 무부하의 최소 응답 지연보다는 명령 순서, 장애 격리 및 과부하 시 자원 상한을 우선합니다.

#### 검증 방법

```sh
cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml
cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml private_bus_ -- --ignored
```

별도 worktree에서 기준과 변경을 같은 Rust 툴체인·release 프로필로 빌드한 뒤:

```sh
python3 -B tests/benchmark_shell_bus.py --baseline /absolute/path/to/baseline/marshmallow-daemon --candidate /absolute/path/to/candidate/marshmallow-daemon
```

Linux `dbus-run-session`, `busctl`, Python 3 및 /proc 필요. 각 실행은 별도 D-Bus 세션과 임시 shell.qml, 통제된 150ms 합성 qs 프로세스를 사용하므로 실제 데스크톱·잠금을 건드리지 않습니다. 8건 및 32건 동시 요청에서 완료 수, 거절 수, 자식 동시 실행 피크, 데몬 스레드 샘플 피크 및 D-Bus 응답 시간을 각각 출력합니다. 32건 과부하 시 완료 수가 다를 수 있으므로 단순 총시간을 처리량 향상으로 해석하지 않습니다. 실제 Qt/Wayland 렌더링·잠금 확인 및 전력·RSS·strace 측정은 별도입니다.

원본 main의 Runtime recovery and integration CI(47984999325)는 성공했고 Rust 일반 검사 35+50+1건, private bus 24건이 통과했습니다. 해당 결과는 기준 버전이며 본 변경의 실행 결과가 아닙니다. 이 작업 환경에서는 Rust 툴체인과 GitHub 직접 네트워크 접근이 없어 신규 Rust 회귀 테스트와 두 바이너리 전후 측정은 로컬 실행하지 못했습니다. 실제 CI 결과를 확인하기 전 병합하지 않습니다.

## `SHELL-IPC-PIDFD` — 셸 IPC 자식 종료의 이벤트 기반 대기

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. org.marshmallow.Shell의 단일 bounded worker는 qs ipc 명령을 실행한 후 10ms마다 try_wait + sleep을 반복한다. 짧은 실행에도 다음 tick까지 결과가 지연되고 긴 실행은 대기 중 반복 wakeup이 발생한다. Linux pidfd_open + poll로 직접 소유한 자식의 종료 이벤트를 대기하고 동일 Child::try_wait로 exit status를 수거한다. pidfd 실패는 기존 polling 폴백, EINTR은 남은 deadline으로 재시도, timeout/error는 기존 kill+wait, 재실행 없음. FIFO/큐 상한/3초 총 deadline/실패 메시지/allowlist 유지. pidfd는 OwnedFd로 정리된다.

#### 실제 OS fixture (Rust가 아닌 Linux CPython)
Linux 6.18.64, os.pidfd_open 및 select.poll 지원. 동일한 sleep child를 20회 교차(1회 warmup), spawn 완료 후 대기만 측정. median:
| child sleep | 기존 10ms polling | pidfd | 대기 probe 수 |
|---|---:|---:|---:|
| 0ms | 10.099ms | 0.868ms | 2→1 |
| 25ms | 30.296ms | 26.006ms | 4→1 |
| 105ms | 111.225ms | 106.144ms | 12→1 |

이 probe count는 Python poll/try_wait 호출 수이지 전체 syscall/wakeup count 아님. 실제 Rust binary/qs UI/OS 전력은 측정 전. 신규 Rust 회귀에서 정상·비정상 종료, timeout/kill/reap, 강제 fallback, 이미 종료된 child 검사. CI에서 `cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml compare_shell_child_wait -- --ignored --nocapture`를 실행하여 실제 production helper 두 경로를 각각 20회 교차 비교. 로컬 Rust toolchain 없음.

## `SHELL-OUTPUT-IDENTITY-BEFORE-GEOMETRY` — 화면 식별과 기하 관측의 분리

기준 main 16a4d8c568bd56edc8df0052e80f53591b2b710f. Wayland [wl_output.name](https://wayland.freedesktop.org/docs/html/apa.html) 및 [xdg-output](https://wayland.app/protocols/xdg-output-unstable-v1): 이름은 현재 compositor instance의 live globals에서 유일하나 재연결 시 재사용될 수 있다. #1527은 outputctl의 활성/비활성 백엔드 목록이며 본 변경은 실제 QML screen 객체를 사용하는 창 귀속·독·활성 화면 계산에 해당한다.

기존 windowOutputTopology는 0 크기/비정상 좌표 객체를 먼저 제거하므로 동일 이름의 다른 live 객체를 정상 화면으로 잘못 확정한다. 이름 검증을 기하 검증보다 먼저 수행하며, 명확하지 않은 이름은 전체 topology를 거절한다. 다른 이름의 일시적 기하 누락은 기존 정책대로 제외. 명시적 compositor output은 기존 windowsWithOutputs 계약 그대로 유지. activeScreen도 동일 validator를 사용해 first-match 우회를 제거한다. 설치·의존성·IPC·시각 토큰 변경 없음.

검증: 고정 main과 후보 전체 StandaloneLogic.js를 동일 V8 격리 환경에서 실행, 새 회귀 72 assertions 중 main 60 불일치 → 후보 72 모두 통과. 추가로 정상 16-output 10,000개 geometry 입력 전후 귀속 결과 동일. QML activeScreen 연결은 정적 검토. 실제 Node suite, Qt, Wayland hotplug, 물리 출력 미실행. 기존 tests/test_standalone_logic.js 및 CI 사용. 실제 GPU/프레임 개선은 주장하지 않는다.

## `SPARSE-KERNEL-COPY` — Large sparse extent kernel transfer

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 기존 희소 파일은 SEEK_DATA/SEEK_HOLE로 빈 영역을 생략하지만 모든 data extent를 사용자 공간 read/write. 기존 8MiB kernel threshold, 1MiB chunk, 같은 filesystem 조건을 각 큰 extent에 적용. _copy_kernel 시작 논리 offset 추가; 부분 전송 후 unsupported/zero 시 정확한 현재 offset에서 일반 read/write로 복귀, 남은 extent에서는 kernel 재시도 없음. 작은/전체 hole 및 밀집 파일 기존 처리, source identity/취소/진행률/배타적 publish/fsync 계약 유지.

#### 검증
Linux 실제 임시 FS, CPython 3.13.5, 논리 256MiB / data 64MiB (32MiB 두 extent), 6회 교차 + warmup. 정확한 생산 함수 블록 FNV-1a 85094407 / 9aa58d40. payload+file fsync 측정(파일 열기/닫기, staging/publication/directory sync 및 checksum 제외).
- 기준 ms: 63.891,48.241,43.625,42.548,53.469,64.217; median 50.855
- 후보 ms: 35.471,35.709,35.116,34.987,36.016,36.087; median 35.590 (30.0% 단축).
- 실제 payload calls read/write 64/64 → copy_file_range 64 (나머지 seek/fsync 등 별도); 모든 파일 SHA-256/size/sparse 및 progress 동일.
- 부분 전송 512KiB 후 EOPNOTSUPP injected: 시작 16MiB → 16.5MiB 정확한 오프셋, 이후 extent kernel 재시도 없음.
- 신규 full copy_file regression tests: 실제 kernel/fallback, partial+4 errno/zero, hard error/cancel/no publication. 기존 small sparse tests 유지. 전체 repository checkout 및 Qt unavailable, CI 미실행. 파일시스템/장치별 성능 다를 수 있고 전체 복사 latency 측정 아님.

## `SPECTRUM-NATIVE-MONITOR-POLICY` — 오디오 스펙트럼의 네이티브 모니터 정책

#### 원인

PulseAudio의 `@DEFAULT_MONITOR@` 별칭을 `pw-record --target`에 그대로 전달하고 있었습니다. PipeWire의 target은 auto, 0, object.serial 또는 node.name입니다. 또한 최신 pw-cat은 stdout의 기본 컨테이너를 AU로 문서화합니다. 분석기는 헤더 없는 24 kHz mono s16 PCM을 전제로 합니다.

#### 변경

- PulseAudio 경로는 유지합니다.
- 네이티브 경로에는 `stream.capture.sink=true`를 지정하여 WirePlumber의 출력 모니터 선택 정책을 사용합니다.
- `node.dont-move`, `node.dont-reconnect`, `state.restore-target=false`를 요청해 이전 캡처 장치 복원과 재연결을 억제합니다.
- `--raw`로 PCM 계약을 명시합니다.
- 사용자 정의 세션 매니저가 정책을 무시하는 환경에서 링크 자체를 강제로 검증하는 보안 경계는 아닙니다. 실제 PipeWire 환경에서 기본 출력/입력 동시 존재, 출력 제거, 기존 입력 대상 복원 여부를 추가 확인해야 합니다.

#### 근거

- https://pipewire.pages.freedesktop.org/pipewire/page_man_pw-cat_1.html
- https://pipewire.pages.freedesktop.org/wireplumber/policies/linking.html
- https://pipewire.pages.freedesktop.org/wireplumber/resources/releases.html
- https://pipewire.pages.freedesktop.org/wireplumber/daemon/configuration/stream.html

#### 검증

Rust 명령 생성 회귀 테스트를 추가했습니다. 이 작업 환경에는 Rust 및 PipeWire 런타임이 없어 실제 Rust 테스트와 오디오 라우팅 검증은 CI/실기기에서 필요합니다. 명령 구성만 정적 검사했습니다.

## `STACK-RECONCILIATION-20261208` — 창 관리 임계 경로 — 최소 z-order 재조정 (2026-12-08)

기준: main `9d857882a6855d74394680e8fd0b918cbae4f66a` (통합 #925). #927 프레임 복구, #922 터치 취소, #924 크기 제약, #935 셸 큐 순서 등은 변경하지 않는다. 별도 운영체제 기능을 복제하지 않고 클릭·앱 전환·스냅·배치가 동일한 Stack/Space 계약을 사용하도록 비용을 줄인다.

#### 근거

- [Windows Snap Assist](https://learn.microsoft.com/en-us/windows/apps/desktop/modernize/ui/apply-snap-layout-menu): 연속 배치의 효율, 앱의 최소 크기와 실제 배치 계약이 필요.
- [iPadOS 창 모드](https://support.apple.com/en-us/125309): 터치 앱 전환·창 조절. 입력 방식이 달라도 창 선택의 정합성이 중요.
- [GNOME 포커스 탈취 방지](https://blogs.gnome.org/shell-dev/2024/09/20/understanding-gnome-shells-focus-stealing-prevention/) 및 [KWin 동작 설정](https://docs.kde.org/trunk_kf6/en/kwin/kcontrol/windowbehaviour/index.html): 사용자 의도와 앱 요청의 구분. 이번 변경은 활성화 권한이나 포커스 정책 자체를 바꾸지 않는다.
- [COSMIC 단축키](https://support.system76.com/support/pop-cosmic-keyboard-shortcuts), [Hyprland dispatchers](https://wiki.hypr.land/0.54.0/configuring/dispatchers/), [Niri recent windows](https://niri-wm.github.io/niri/Configuration%3A-Recent-Windows.html): 그룹, 방향, 최근 창 순서 등 다양한 작업 흐름. 물리 z-order와 선택 정책을 분리하고 기존 순환 계약을 유지한다.
- [Smithay 0.7 Space 소스](https://docs.rs/smithay/0.7.0/src/smithay/desktop/space/mod.rs.html): raise_element는 선형 위치 탐색, 제거, push, z-index 정렬을 수행한다. false는 활성화 상태를 변경하지 않는다. elements()는 back-to-front 순서다. 외부 코드 복사 없이 공개 API와 독자 알고리즘을 사용했다.

#### 비용과 불변식

기존 sync_space는 순서가 이미 같은 경우에도 N번 raise하고 전체 Window 핸들을 복제한다. 새 경로는 동일 순서에서 비교 후 즉시 반환하고 redraw 요구는 유지한다. 동일한 고유 창 집합 및 단일 z-index일 때 현재 순서의 부분수열인 목표 순서의 최장 접두부는 그대로 두고, 나머지만 목표 순으로 raise한다. 그 접두부보다 더 많은 창을 남길 수 없다(raise하지 않은 창들의 상대 순서는 불변이며 raise된 창은 그 뒤로 이동). 집합 불일치 또는 복수 z-index에서는 원래 전체 재생으로 돌아간다. 창 순환은 기존의 인접 슬롯 교환을 순회 중 실행해 슬롯 Vec 할당을 없앤다. 최소화/다른 작업 공간 슬롯은 불변이다.

#### 동일 입력에서의 연산 횟수 (시간 측정 아님)

| 창 수 | 기존 모든 sync | 변경: 동일 순서 | 변경: 단일 승격 또는 역순환 | 변경: 정순환 |
|---:|---:|---:|---:|---:|
| 4 | 4 | 0 | 1 | 3 |
| 16 | 16 | 0 | 1 | 15 |
| 64 | 64 | 0 | 1 | 63 |
| 256 | 256 | 0 | 1 | 255 |

JavaScript 독립 모델에서 같은 초기 순서/목표 순서로 기존 전체 raise와 최소 접미부를 비교: 0–8개 창의 순열 46,234개, 멤버십 불일치 포함 154개, 슬롯 마스크·순환 방향 2,046개에서 동등성을 검사했다. 이것은 Rust 컴파일/Smithay 실행/실기기 지연 벤치마크를 대체하지 않는다. Rust 단위 테스트에는 0–7 순열, 멤버십 불일치, 동작별 연산 횟수, 숨김/타 작업 공간 포함 마스크를 추가했고 실제 xdg-shell 테스트에는 Space/Stack 순서와 포커스, geometry 및 숨김 불변식을 추가했다.

#### 검증 및 남은 범위

- 이 작업 환경의 git clone은 DNS 실패, rustc/cargo는 사용 불가. Rust red/green, 전체 테스트, MSRV, CI 완료는 확인하지 못했다.
- 기존 compositor 워크플로의 cargo build/test 및 MSRV 검사를 사용한다. main의 push compositor CI는 조회 당시 pending이었다.
- 동일 장치에서 4/16/64/256개의 실제 창을 열고 100회 이상 클릭 승격·Alt+Tab/역순환·스냅을 반복해 p50/p95/p99 이벤트 처리 시간, frame/presentation 지연과 CPU 사용률을 전후 비교하는 후속 실측이 필요하다. nested 결과와 GPU/DRM 실기기 결과는 구분한다.
- 프로토콜 변경 없음. Wayland 입력/포커스 정책, 사용자 지정 workspace, 창 복원, lock과 layer 우선순위는 기존 코드 유지. 실제 프로토콜 테스트 결과를 확인하기 전에는 병합하지 않는다.
- macOS/Android 실제 장치 및 전체 경쟁 환경의 런타임 비교는 미실행. 기존 제품의 전체 우월성이나 FPS 향상을 주장하지 않는다.

## `START-BUNDLE-COVERAGE-20261210` — 설치 파일 검증 누락 복구

기준 `cd6e95371edb592c25500a3e45a91b89a428ec21`. [실패 CI](https://github.com/choru06/Marshmallow/actions/runs/48476645726), job 148913731614의 `test_start_check_lists_every_runtime_file_in_the_shell`에서 시작 스크립트 필수 파일 목록 누락 확인. `ArtworkArrival.js`와 `RecentOpenLogic.js`는 실제 MediaArtwork.qml, RecentFilesCard.qml에서 import한다. `standalone/compositor_ipc.py`는 MIT 셸과 별도 compositor CLI 사이의 배포 helper다. 세 파일 모두 기존 common required 목록에 포함; optional/Plasma 경계 유지. 누락 시 런타임 진입 전 start.sh와 doctor가 실패를 표시한다. GPL 영역 수정 없음.

검증: 고정 Git tree 전체 (392 runtime paths, tree not truncated)와 doctor.required_files의 두 정규식에 동일한 파서를 적용해 목록 대조. 기존 필수 파일 3개 누락 → 0개, 420개 전체 목록 경로가 Git tree에 존재, 기존 optional 4개만 제외, standalone 목록에도 세 파일 존재. 실제 Python test_doctor.py 및 sh 실행은 full checkout 불가로 미실행. CI 확인 필요. 목록을 자동으로 모든 파일에서 생성하는 접근은 부분 설치의 누락을 검출하지 못해 제외.

## `START-GUARD-PIDFD` — 시작 보호 프로세스의 SIGCHLD 차단 환경 pidfd

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. launcher가 SIGCHLD를 차단하면 startup guard는 셸 수명 내내 0.2초마다 poll한다. 기존 supervisor의 pidfd 접근과 같은 패턴을 startup guard에 적용한다. SIGCHLD가 차단된 경우만 자식 pidfd를 selector에 등록; 성공 시 timeout 없이 wait. pidfd 없음/open 실패/등록 실패는 기존 0.2초 fallback. signal mask, 종료 signal dispatch, 기존 lock 및 child 종료 정책 불변. pidfd readiness를 signal socket으로 착각하지 않고 해당 socket이 ready일 때만 drain; 등록 실패 및 정상 종료 FD 회수.

Linux 컨테이너에서 _child 전체 함수 추출본으로 실제 Python 자식 + 실제 blocked SIGCHLD 사용: baseline 3/3 신규 테스트 실패(pidfd 미사용), 후보 3/3 통과, FD 수와 signal mask 유지. 1.1초 sleep child 3쌍 AB/BA: 기준 selector waits 11/10/10, empty wakes 10/9/9; 후보 waits 1/1/1, empty wakes 0/0/0. Python wrapper launch overhead 포함, elapsed 성능/전력 개선 비율 주장 없음. 정상 SIGCHLD 환경의 기존 무폴링 동작은 그대로. 전체 CI 및 실제 Wayland 장시간 전력 미검증.
```sh
python3 -B tests/test_session_start_guard.py
git show a71d92b0f9588771014f91f1316386182dcb86b1:companion-shell/standalone/session_start_guard.py >/tmp/mm-guard-base.py
python3 -B tests/benchmark_start_guard_pidfd.py --baseline /tmp/mm-guard-base.py --candidate companion-shell/standalone/session_start_guard.py
```

## `START-GUARD-STATE-PUBLICATION` — 세션 시작 보호 기록의 inode 기반 게시 경계

기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 _save는 fsync 후 staging name을 os.replace하여 교체된 inode를 정상 state로 게시할 수 있었으며, child 실행 중 변경된 기록을 덮어쓸 수 있었다. 실제 filesystem fixture에서 fsync 직후 이름 교체를 주입해 baseline이 foreign 내용을 state.json으로 게시하는 것을 재현했다.

O_PATH pin 후 type/owner/mode/link count/size 검증, 검증된 inode만 읽기, 읽기 및 파싱 이후 stamp 재검증. run은 시작 시 관측한 state stamp를 종료 시 저장까지 전달. 첫 게시 시 pinned fd link로 atomic no-replace, 기존 기록 업데이트는 directory lock과 observed stamp 확인 후 rename, 게시 inode/metadata 검증 및 foreign staging 보존. 기존 boot/version/clock/lock/child 종료 정책 유지. 비협력 동일 UID writer에 대한 atomic compare-and-swap은 아니며 final check와 rename 사이의 외부 수정 가능성 및 directory 경로 교체는 별개 문제다. 실제 저장 충돌은 성공으로 보고하지 않는다.

로컬 CPython 3.13.5 실제 임시 filesystem, 추출한 함수로 6/6 통과(root), 일반 사용자 nobody로 6/6 재통과. staging swap, existing/initial appearance, hardlink/FIFO/symlink content open 거절, parse 동안 교체와 FD cleanup, initial publication race, 일반 저장/갱신 및 boot 변경 검증. 기존 test_session_start_guard_boot.py direct helper 호출 갱신, 신규 tests 6개. full checkout/CI 미실행; 기존 #1429 child wait PR과 분리.

재현: python3 -B tests/test_session_start_guard_boot.py

## `STATE-MARKS-CADENCE` — State Marks cadence diagnosis

Historical #1403 run 48212798741 artifact 16248365624, exact baseline 8c1df618 / feature ea44557e. Downloaded and analyzed all four timing.json reports. Each has 18 trials, 210 swaps, 192 intervals. The 12 intervals >=30ms in each report occur only as the final observed interval of their respective trials.

| appearance | revision | all P95 | nonfinal P95 | final P95 | >=30ms nonfinal/final |
|---|---|---:|---:|---:|---:|
| light | baseline | 40.4076 | 20.3665 | 50.6823 | 0/12 |
| light | feature | 40.4409 | 20.3831 | 50.6334 | 0/12 |
| dark | baseline | 40.4433 | 20.4403 | 50.7543 | 0/12 |
| dark | feature | 50.6102 | 20.4621 | 50.8817 | 0/12 |

Units ms. No frame samples discarded. The dark all-P95 delta reflects 40/50ms final interval distribution, not a measured sustained rendering slowdown. It does not prove those gaps are idle or harmless. A frame callback measures cadence, not GPU cost.

The new pure analyzer validates complete positive finite frame records, matching trial order/runtime, counts and publishes all/nonfinal/final explicitly. The new workflow pins original base, exact feature and the already successful corrected fixture 3bf39783 from #1403. It measures both qWait and a precise Qt event loop in balanced A/B/B/A order, 12 actual clicks each block per appearance/revision, captures per-frame timestamps and actual paintedIndex change traces and checks final target. No production code modification, no claims about GPU or causality before results. Existing #1440 is a separate production animation change and is intentionally not mixed into the historical diagnosis.

## `STATUS-CHIP-SEMANTIC-CLOCK` — Sugar Beads — 저장 상태와 장식 clock

저장 실패는 실제 kind/label과 즉시 같은 글자·색·도형·접근성 alert로 표현한다. 이전 색과 새 글자가 섞이는 보간 제거. 성공의 기존 자동 정리 timer는 유지하되 실제 applied에서만 만료. 숨김/최소화/비활성에서 reveal 및 nudge 정착. Saving의 반복 clock은 실제 saving + 보이는 호스트 + ambient/spatial 허용 조건에서만 동작. 세 설탕 방울은 하나의 phase로 면적 보존 ellipse와 짧은 lift를 사용한다. RTL pill 배치와 고대비 경계 보강. 실제 JS 신규 135100개 단언 통과, QML 상태/숨김/실패 회귀 추가. Qt 런타임 미실행.

## `SUPER-TAP-OWNERSHIP` — Super Tap Ownership — 단독 Super 입력의 실행 승인

기준 main `89803b18d0a8aba6cf74be668e802a0a3b59988d`. 새 Super tap은 현재 수정자 상태만 보고 arm하므로 일반 키→Super, 왼쪽 Super→오른쪽 Super, 반복 press, 명시적 Super binding에도 단독 실행이 남을 수 있다. pointer button 이벤트의 backend entrypoint에서만 취소되어 직접 전달 경로와 gesture/tablet/lock 경계도 누락되었다.

- Smithay dispatch 직전 pressed_keys가 비었는지 확인, 단독 release도 확인. 모든 새 press는 기존 arm을 폐기한다.
- pointer/keyboard grab, compositor-owned contact, tablet contact, client gesture가 진행 중인 경우 승인하지 않는다. 명시적 binding이 실제 소비한 경우 implicit launcher를 폐기한다.
- pointer button 공통 경로, 유효한 gesture begin, tablet contact/button, keyboard removal, session lock/unlock에서 기존 승인을 폐기한다.
- 기존 실제 키 전달, 소비된 release, 접근성/단축키 및 lock 정책을 유지한다. 실제 앱 launch를 피하는 TestServer 회귀를 추가해 정상 arm, 역순 chord, 양쪽 Super, 직접 pointer 및 gesture에서 cancel을 검사.
- 로컬 Rust/Cargo toolchain과 GitHub DNS가 없어 Rust 실행 미확인. 실제 compositor CI에서 검증하기 전 draft 유지.

## `SYSTEM-SETTING-INTENT` — Sugar Intent — 시스템 설정의 관측과 승인

확대 배율·시간대·NTP 쓰기 액션은 누른 시점의 화면 세대/대상/관측값을 보존한다. A→B→A 변경도 기존 접촉을 무효화한다. 숨김·비활성·최소화에서는 관측/선택을 폐기하고 복귀 시 읽기만 요청한다. 기존 bridge의 비교 후 쓰기 계약 유지. 시간대 검색은 공백/슬래시/밑줄/하이픈 단어를 지원하고 IME 조합 중 적용 금지. JS 격리 2032개 단언 통과. Qt 회귀 추가, 실행 미완료.

## `THEME-PREVIEW-POLICY` — Theme Preview — 접근성·재질 미리보기의 일치

불완전한 레시피는 현재 고대비/투명도 줄이기를 보존하며 전체 초안에서 명시한 설정은 그대로 반영한다. 고대비에서는 유리 재질의 별도 ink 혼합을 하지 않아 실제 Config와 일치한다. 선택/버튼 및 배경의 색상 보간을 제거하여 대비 수치와 표시색 사이의 과도기 불일치를 방지한다. ThemePreview의 pressed/pressedStrong/ripple/stroke도 실제 팔레트 토큰을 사용한다. JS 171개 단언과 실제 QML 비교 테스트 추가. Qt 런타임 미검증.

#### 조합판의 움직임 견본

추천 움직임은 실제 적용된 테마가 아니라 현재 보고 있는 조합판의 버튼 재질을 기준으로 계산한다. 한 번에 하나의 미리보기만 모션을 활성화하며, 열린 견본에는 기존 움직임 정책과 공개 timing/override만 복사한다. 원본 설정이나 메모·즐겨찾기는 전달하지 않고 개인 데이터 변경으로 견본을 재구성하지 않는다. 조합판에서 움직임은 비교만 하며 외형 조합이 적용된 뒤 명시적으로 모션을 선택한다. JS는 모든 레시피×부위 및 독립 정책, Qt는 조합판/현재 견본 전환, reduced motion, 쓰기 횟수와 실제 렌더 readback을 검증한다. 실기기 성능은 별도다.

#### 시맨틱 팔레트 캐시

팔레트의 계산 결과는 부위에 배치된 순서가 아니라 유효 재질 집합·활성 색상·대비·반투명 극단에 따라 결정된다. 기존 정확한 입력 키 경로를 유지하면서 다른 입력도 동일한 의미 키이면 재사용한다. 휴면 색상(팔레트 모드의 직접색, 자동 눌림 색 등), 비반투명/투명도 감소의 불투명도 변화, 역할 순열은 shade search를 다시 하지 않는다. 활성 입력과 접근성 정책이 바뀌면 새 결과를 계산한다. 캐시는 24개로 제한되며 기존 결과를 읽기 전용으로 취급한다. 유효하지 않은 비유한 불투명도는 90%로 안전하게 대체한다. `tests/test_palette_cache_equivalence.js`는 uncached solver와 결과를 정확히 대조한다. `node tests/benchmark_palette_semantic_cache.js /path/to/baseline`는 동일 240회 안정/변형 호출의 A/B 분포를 기록하며 Qt/GPU 프레임 시간이 아니다.

#### 실제 광학 기여도에 따른 초기 Canvas 생략

셸의 구조적 마감 정책은 이미 생성한 Canvas를 보존한다. 단, 초기 광택·질감·장식·효과가 모두 0이거나 해당 크기에서 그릴 수 없는 장식만 있으면 새 Canvas를 만들지 않는다. 새 가시 기여가 생기면 기존의 취소 가능한 다음 이벤트 턴에서 생성한다. 이미 사용 중인 Canvas의 기여도가 0이 될 때는 투명한 캐시로 반드시 지운 뒤 유지한다. 실제로 그리지 않는 채널의 강도 및 무기여 상태의 색상/품질 변경은 새 paint request를 만들지 않는다. 셸과 MallowKit은 같은 contribution helper를 사용하며, 네이티브의 기존 Loader 수명 정책 및 접근성·GPU 예산을 유지한다. 크기 변경은 기존 hold/throttle 규칙을 따른다. 이 최적화는 실제 픽셀·레이아웃 변경을 목표로 하지 않는다.

## `TIMER-TRANSITION-OWNERSHIP` — Timer transition ownership

기준 main 4068742b6841770d66a9997b00be68399993202e. QML의 propertyChanged 및 설정 저장 콜백은 동기적으로 재진입할 수 있다. 이전 tick은 remaining/finished/endsAt을 순차적으로 변경하면서 다른 timer action이 중간 상태를 변경할 수 있었다. 완료 신호의 재진입은 기존에 허용했지만 그 이전 property boundary는 보호하지 않았다.

모든 공개 상태 변경(시작, 종료, 일시정지, 재개, 추가/차감, reset, restore, retry)과 tick은 하나의 비통지 transaction gate를 소유한다. 내부 advanceTick은 동일 트랜잭션에서 실행하고 완료 event를 immutable snapshot으로 보관한다. Gate 해제 후 완료/소리 신호를 전달하므로 완료 처리에서 새 세션을 시작하는 기존 기능은 보존한다. 중간 동기 신호의 새 조작은 false로 거부한다.

V8 production source regression: 8/8, 225 assertions; 신규 reentry 테스트의 원본 실패 2건. Native Qt integration regression added, execution pending.

## `TOAST-READING-ANCHOR` — Toast Reading Anchor

알림 팝업 스택을 스크롤해 읽는 중 도착/제거가 발생하면 살아 있는 가시 카드의 화면 상대 위치를 보존한다. 상단에 있을 때는 새 알림이 먼저 보이는 기존 정책, 사용자의 진행 중 drag/flick 우선, 카드 identity/수명/expiry 계약 유지. 범위 밖에서만 clamp하고 변경 없는 경우 cancelFlick하지 않는다. Set으로 삭제 lookup 및 소유 Timer로 수명 관리. 실제 JS 검증 3996개 단언 통과. 기존 Qt 팝업 회귀 추가. Qt/Wayland 런타임 미확인.

## `TOUCH-OWNERSHIP-NOTIFICATION` — Touch ownership notification — live QML reentry

기준 cd6e95371edb592c25500a3e45a91b89a428ec21. 실제 [Qt CI](https://github.com/choru06/Marshmallow/actions/runs/48476645208/job/148913729808)에서 ScrollContactLock의 count/locked와 PointerPull의 holding이 reentrant observer에 의해 binding loop를 발생시켰다. 원자적 JS state 원장과 단조 token/episode를 유지하고, count/locked/holding/lockedViews를 직접 저장한다. 각 public property 쓰기 이후 원장 identity를 확인해 중첩 요청이 생성한 새 상태를 이전 호출이 덮지 않는다. ScrollContactLock은 locked=true 동안 count>0을 유지하는 순서로 알린다. PointerPull은 old lease를 retirement 후 해제하고, 새 owner의 token은 건드리지 않는다. 외부 소비자는 공개 mirror를 읽기 전용으로 취급해야 한다. 실제 QML regression 기존 유지. adapter scroll 7/7 (89 assertions), pointer 7/7 (89 assertions). 실제 Qt CI 재검증 대기.

## `TOUCH-SLOT-COLLISION-BOUND` — 물리 터치 슬롯 충돌 탐색의 복잡도 제한

기준 main: da4bce187ead90236a5bd12cf4e152bbd63aafb8. 장치별 로컬 touch slot을 seat wire ID로 변환할 때, 기존 충돌 경로는 후보마다 전체 활성 접촉을 순회했습니다. 일반 raw ID 경로는 그대로 두고, 충돌/invalid ID일 때만 활성 signed wire ID 집합을 구축합니다. 기존 가장 작은 빈 ID 선택, anonymous slot, 음수 wire ID 충돌 방지, drain/cancel/reset 의미를 보존합니다. 지속 캐시를 두지 않아 이중 상태 불일치 위험이 없습니다.

독립 V8 상태 모델: 40,000 operations/80,000 비교(반환값 및 전체 상태) 일치. 밀집 충돌에서 누적 ID 검사/집합 항목 접근 모델:

- 12 contacts: 363 → 154
- 64 contacts: 45759 → 4158
- 144 contacts: 508079 → 20878
- 256 contacts: 2829055 → 65790

이는 알고리즘 work 모델이며 Rust 벤치마크가 아닙니다. 실제 Rust regression 두 개 추가: sparse/anonymous/invalid, drain/reuse, dense 256 contacts와 3 간격 재할당. Cargo 환경 부재로 컴파일/Wayland/libinput 실기 테스트 미실행. CI에서 `cargo test --manifest-path compositor/Cargo.toml physical_touches` 실행 필요.

## `UNKNOWN-AUDIO-GAIN` — 오디오 측정값과 장치 권한 분리

- 음량은 유한한 비음수 값이며 QML int 범위 안에 있어야 한다. 상세 패널의 기존 검증을 빠른 제어에도 공유한다.
- 실시간 출력이 준비되었지만 음량이 알려지지 않은 경우 이전 브리지 값으로 대체하지 않는다. 슬라이더는 표시하지 않으며 장치 소유권은 보존한다.
- 상대 음량 변경은 알려진 측정값에만 허용한다. 절대 변경 및 음소거는 기존 실시간 장치에서 계속 허용한다. 음소거 확인은 음량 확인과 독립적이며 잘못된 음량을 스냅샷에 기록하지 않는다.
- 테스트: 저장소 QML 함수 및 JS 테스트 본문을 V8에서 실행 (Node API 대체 어댑터). 28/28, 305 assertions. 실제 Qt/PipeWire 런타임 검증은 CI 대기 중.

## `WEATHER-OBSERVATION-SURFACE` — Weather Observation — 관측과 상태 표현

알 수 없는 하늘을 구름으로 표시하지 않는다. 실제 관측에 따라 일기와 주야 glyph를 선택. 이전 데이터 갱신 중 stale 및 접근성 설명을 보존한다. 자동/수동 네트워크 재시도 동안 기존 버튼 포커스를 유지하고 중복 요청을 차단한다. 한 번의 정착 Timer로 완료된 재시도 포커스를 복원한다. 기존 지역 토큰, 동의, 요청 제한 유지.

실제 JS 함수 신규 16개 단언 통과, QML fixture 회귀 추가. Qt/Wayland 및 실제 화면 미검증.

## `WIDGET-TRUTHFUL-PROGRESS` — Sugar Progress — 실제 상태를 표현하는 위젯

습관 카드의 낙관적 입력은 유지하되, 저장된 횟수는 채운 설탕막, 아직 확정되지 않은 차이는 외곽선으로 분리한다. 목표 달성 체크는 저장이 확인된 뒤에만 나타난다. 진행률과 접근성 설명은 입력과 저장된 값을 구분한다. 폭이 아니라 정규화 fraction을 애니메이션하고 리사이즈와 RTL은 직접 반영한다. 덮인 바탕화면에서는 count pop과 fill clock을 정지한다. 기존 저장 큐, 실패 처리 및 버튼 동작 유지.

시스템 카드의 시간축은 관측 timestamp에 의해 결정된다. 60초 window와 최대 60개 샘플, 같은 timestamp의 마지막 값 대체, 역행/공백/잘못된 값의 구간 분리. 기존 Canvas 두 개를 유지하고 추가 프레임 루프나 타이머 없음. 실제 1초와 3초 간격을 동일한 거리로 표현하지 않는다.

신규 두 JS 테스트 본문 및 실제 SystemMetrics.js 함수 실행 347391개 단언 통과. 기존 QML 위젯 테스트 확장. 로컬 Qt/Wayland, GPU 및 실화면 검증은 미완료.
