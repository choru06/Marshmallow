# 런처·통합 검색·빠른 도구·창/작업 공간 PR 기록

> [문서 아카이브 목차](README.ko.md) · [공개 기술 연구 목차](../research/README.ko.md) · 통합 항목: **25건**

앱 보관함, 통합 검색, 빠른 도구 탭, 창 제어·스냅 그룹·작업 공간 탐색 관련 PR 설계·검증 메모 통합본입니다.

## 수록 항목

| 원본 파일명 | 요약 제목 |
| --- | --- |
| `DESKTOP-CATALOG-PAGE-COST.ko.md` | 통합 탐색 카탈로그의 요청 비용 제한 |
| `DESKTOP-NAVIGATION-QUERY-PLAN.ko.md` | 통합 탐색의 요청 단위 검색 계획 |
| `DESKTOP-WIDGET-INPUT-REGIONS.md` | Desktop widget input regions |
| `GROUP-CONTROL-BOUNDED-SYNC.ko.md` | group-control CLI: bounded Wayland sync |
| `GROUP-CONTROL-TARGET-RESOLUTION.ko.md` | 창/그룹 명령 대상의 단일 관측 해석 |
| `GROUP-QUERY-OBSERVATION-INDEX.ko.md` | 검색·카탈로그 요청의 그룹 관측 재사용 |
| `GROUP-RESTORE-SUSPEND-DEADLINE.ko.md` | Auto restore: suspend-inclusive intent lease |
| `GROUP-SESSION-READ-GENERATION.ko.md` | 스냅 그룹 복원 파일 읽기 세대 검증 |
| `LAUNCHER-FOCUS-TRANSACTION.ko.md` | 앱 보관함 포커스 트랜잭션 |
| `LAUNCHER-INCREMENTAL-INDEX.ko.md` | Launcher current-generation index rebuild |
| `LAUNCHER-PREFIX-BRANCH-CACHE.ko.md` | 런처 캐시 분기 검색 — 2026-12-10 |
| `LAUNCHER-PREFIX-RANKING.ko.md` | Launcher incremental literal ranking |
| `SEARCH-KEY-IDENTICAL-NFC.ko.md` | Shared Unicode search key: skip identical final NFC |
| `SHORTCUT-PROFILE-TRUTH.ko.md` | 실제 세션 단축키 안내 |
| `SWITCHER-PRESS-IDENTITY.ko.md` | 전환기 카드의 누름 소유권과 좁은 화면 제목 |
| `TEXT-BOUNDED-WORK.ko.md` | Text transforms — duplicate keys and bounded preview |
| `WINDOW-AUTHORITY-IPC.ko.md` | 창 명령 권한 확인의 IPC 비용 |
| `WINDOW-MOVE-PRESS-INTENT.ko.md` | 창 이동의 누름 의도와 작업 공간 세대 |
| `WINDOW-QUERY-PLAN.ko.md` | 창 검색 쿼리 계획 재사용 및 로딩 계측 |
| `WINDOW-REQUEST-TRANSACTION-BOUNDARY.ko.md` | 창 명령의 등록·완료 경계 |
| `WINDOW-RULE-CONFIGURE-OWNERSHIP.ko.md` | Window Rule Configure Ownership — 최초 창 설정과 실제 배치의 일치 |
| `WINDOW-SEARCH-GROUP-TOKEN-CACHE.ko.md` | Window search group token cache |
| `WORKSPACE-MEMBERSHIP-BATCH-FRAMING.ko.md` | Workspace membership batch framing |
| `WORKSPACE-OBSERVATION-BOUNDARY.ko.md` | 작업 공간 복원과 출력 이동의 관측 경계 |
| `WORKSPACE-RESTORE-DISPATCH.ko.md` | 작업 공간 복원: 명령 게시 중 취소와 관측 보존 |

---

## `DESKTOP-CATALOG-PAGE-COST` — 통합 탐색 카탈로그의 요청 비용 제한

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. #1415는 window_search.rs의 페이지 정렬, 본 변경은 독립 desktop_catalog.rs의 앱/그룹/작업 공간 카탈로그. 기존 응답 schema, visibility/active/Z 순서, 유효 marker fallback, query AND/rank, page clamp와 total은 그대로 유지합니다. 공개 [Rust slice select_nth_unstable_by](https://doc.rust-lang.org/std/primitive.slice.html#method.select_nth_unstable_by) API를 사용하며 외부 구현 복사·의존성 추가 없음.

- 빈 검색의 score는 기존 score(&[],fields)=Some(0)입니다. 앱·그룹·workspace의 검색용 Field 생성 생략, 그룹은 표시할 첫 3개 이름만 읽음.
- 대표 창 선택은 기존 max_by_key의 (visible,active,Z) 순서를 유지합니다. snapshot 역순에서 현재 유효 후보보다 이길 수 있는 경우에만 window_marker 호출. 높은 후보의 marker가 없는 경우 다음 유효 후보로 계속 진행. Z는 snapshot enumerate에서 유일.
- 페이지의 양 끝을 선형 partition한 뒤 최대 8개만 정렬. 전체 결과 수 및 페이지 범위 불변.

V8 독립 산술·선택 모델(실제 Rust 실행 아님): 대표 후보 1040 조합 일치, marker 평가 33280→5452; 같은 순위 분류의 1000개 유효 창에서 1000→1. 페이지 4545 조합 일치. 모델의 partition 구현은 Rust 표준 라이브러리와 동일한 알고리즘이라고 주장하지 않으며 계약만 검증. 실제 시간/CPU/GPU 감소율 아님. Rust 회귀 두 개 추가, 기존 compositor CI 대상. Rust compiler/Smithay/Wayland runtime 부재로 컴파일, headless 및 실제 latency 미검증. 실제 앱 8/64/256개에서 빈 검색, 그룹 혼합 검색, p50/p95 및 marker 생성 수 전후 측정 후 병합.

## `DESKTOP-NAVIGATION-QUERY-PLAN` — 통합 탐색의 요청 단위 검색 계획

기준 main: `16a4d8c568bd56edc8df0052e80f53591b2b710f` (Wave 5B). 기존 #1415/desktop catalog의 페이지 부분 정렬과 #1434의 Unicode 입력 계약, #1414/#1435의 누름 의도, #1502 창 이동 의도 및 #1489 프레임 복구와 별개다. 기존 검색 표면에서 반복 비용을 줄이며 UX·권한·페이지 계약을 바꾸지 않는다.

#### 비교 연구와 선택

- [Windows DXGI 유휴](https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/waiting-when-occluded): 불필요한 작업 생략이 중요하다. 앱/그래픽 API에 따른 별도 통합이 필요하다.
- [macOS Core Animation hitch](https://developer.apple.com/documentation/xcode/understanding-hitches-in-your-app): main-thread와 render server의 deadline 분리, 느린 앱 코드도 프레임을 놓칠 수 있다. Apple 전용 렌더 경로는 그대로 가져오지 않는다.
- [iPadOS multitasking](https://developer.apple.com/design/human-interface-guidelines/multitasking): 여러 창의 일관된 탐색, 터치 레이아웃과 상태 복원; 앱의 다중 창 대응이 필요하다.
- [Android SurfaceFlinger / WindowManager](https://source.android.com/docs/core/graphics/surfaceflinger-windowmanager): 버퍼 합성과 입력/창 정책 분리. 모바일 스택과 Linux 데스크톱 프로토콜이 다르다.
- [GNOME Shell overview](https://blogs.gnome.org/shell-dev/author/tbernard/): 실행·전환·시스템 검색을 한 곳으로 통합. 검색과 공간 모델 전환의 일관성이 과제다.
- [KDE KRunner](https://userbase.kde.org/Plasma/Krunner): 다양한 명령/검색 제공자. 제공자 수에 따른 비용을 제어해야 한다.
- [COSMIC launcher](https://system76.com/support/pop-cosmic-keyboard-shortcuts): 열린 창과 설치 앱을 함께 검색. 여러 출처의 순위를 그대로 혼합하지 않는다.
- [Hyprland dispatchers](https://wiki.hypr.land/configuring/core/dispatchers/): 풍부한 창·레이아웃 제어. 사용자 설정과 검색 대상의 동기화 필요.
- [Niri design principles](https://niri-wm.github.io/niri/Development%3A-Design-Principles.html): Overview 전환 중에도 입력 가능, 스크롤 타일링은 임시 창을 기존 배치 변경 없이 열 수 있다. 공간 모델은 현재 Marshmallow와 다르다.

위 자료의 개념을 설계 판단에 사용했으며 외부 코드 복사 없음. 현재 QML의 팔레트/탐색기는 최대 17 프로필×32 앱을 키 입력마다 검색하고, 컴포지터의 창 검색 및 실행 앱·그룹 catalog는 토큰마다 필드를 검사한다. 실제 QML에서 이 검색은 동기 binding으로 실행된다. 검색 점수를 바꾸지 않고 동일한 요청의 중복 정규화·후보 계산만 제거하는 접근을 선택했다. 프레임 스케줄러/입력 처리의 독립 PR과 충돌하지 않도록 범위를 한정했다.

#### 구현

- QML JS: query token 파생 값은 요청마다 한 번 생성. 필드의 compact·한글 초성은 해당 row 안에서 필요할 때만 한 번 생성. 최고 점수 100이면 해당 토큰의 나머지 후보를 검사하지 않는다. 빈 검색에는 필드 정규화 없음. 팔레트의 word 75 및 slash delimiter와 탐색기의 기존 delimiter/점수 차이는 각각 유지.
- Rust: 동일 요청의 lowercase token, compact, 초성 여부와 약어 조건을 준비하여 창/그룹/앱 필드 전체에 공유. substring이 없는 필드는 word split 불필요. exact score에서는 동일 토큰의 후속 후보 생략. direct/peer 가중치, 그룹 식별, 페이지 정렬, 128 scalar/8 token, 기존 권한 및 Wayland IPC 형식 그대로.
- 캐시는 요청/row 내에만 존재하며 제목·프로필을 다음 관측으로 보관하지 않는다. 공개 프로토콜, 의존성, 디자인 토큰, 입력·모션·터치 영역 변화 없음.

#### 검증과 재현

고정 main의 실제 전체 JS 모듈 원문과 후보를 같은 V8 격리 환경에서 실행. 기존 두 Node 테스트 파일과 추가 테스트 본문을 assertion/require 대역으로 실행하여 10 테스트 통과. 44176 assertions (20,000개 결정적 무작위 query/fields × 2 scorer, 99개 localRows 필터/쿼리 비교, 신규 reference 및 기존 테스트 포함). Node runner 및 Qt로 실행한 것은 아니다. 후보의 결과는 기준과 일치.

동일 17×32 profile fixture, 9개 query (빈 검색, 두/여섯 토큰, compact, 한글 초성, miss, workspace, tool, app), 12회 반복씩 15쌍 교대 측정, 3회 warmup. V8 Date.now() ms, 108 localRows 호출/표본; GPU, 실제 키 입력 또는 프레임 시간 측정이 아님.

| 경로 | main P50 / P95 (ms) | 후보 P50 / P95 (ms) |
| --- | --- | --- |
| Palette | 335 / 372 | 167 / 180 |
| Navigator | 228 / 262 | 103 / 120 |

실제 checkout에서 재현:
```sh
node --test tests/test_desktop_palette_logic.js tests/test_desktop_navigator_logic.js
node tests/benchmark_desktop_navigation_rank.js 16a4d8c568bd56edc8df0052e80f53591b2b710f
cargo test --locked --manifest-path compositor/Cargo.toml
python3 -B tests/shell_components.py --require-runtime --suite desktop_palette --suite desktop_navigator --suite window_search
```

Rust에 원래 scorer를 독립 reference로 둔 Unicode/compact/약어 회귀 및 exact short-circuit 검사 추가. Rust compiler/cargo, Qt, Wayland/GPU 환경 부재 및 git clone DNS 실패로 Rust 테스트, 전체 Node suite, Qt, 물리/가상 Wayland, GPU/전력, 프로토콜 적합성 미실행. 새 JS 테스트는 기존 check.yml의 tests/test_*.js, Rust는 기존 compositor CI에 포함. CI 대기 상태에서는 draft 유지. 결과 비교는 순수 검색만 증명하며 체감 입력 지연 개선량은 주장하지 않는다.

## `DESKTOP-WIDGET-INPUT-REGIONS` — Desktop widget input regions

The old window mask was one bounding rectangle. Multi-column layouts include
transparent gutters, padding inside that rectangle and unused tails under
shorter columns. Those pixels unnecessarily blocked input to the desktop.

Use a fixed, bounded union of regions for the eleven supported card identities
and the empty-state card. Geometry is mapped from the live Loader into the
window content item, with explicit transform dependencies, and clipped to the
actual surface size. The mask is empty for hidden, omitted, unloaded or fully
transparent cards and while the desktop board is covered. No persisted settings,
card order or widget state are changed. Rectangles deliberately retain the
card's full rectangular touch target rather than cutting off rounded corners.

Verification: Node geometry tests cover column gutters, empty geometry,
surface clipping and fractional pixels; the Qt test checks delegate lifetime,
hidden, covered and omitted states. Actual Wayland click-through and animated
mask updates still require a native compositor test.

API: https://quickshell.org/docs/v0.3.2/types/Quickshell/Region/

## `GROUP-CONTROL-BOUNDED-SYNC` — group-control CLI: bounded Wayland sync

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 queue.roundtrip은 연결 뒤 registry와 요청 reply를 각각 무기한 기다릴 수 있다. [wayland-client EventQueue](https://docs.rs/wayland-client/0.31/wayland_client/struct.EventQueue.html), [ReadEventsGuard](https://docs.rs/wayland-client/0.31/wayland_client/backend/struct.ReadEventsGuard.html) 계약과 저장소 drm_lease.rs 및 tests/headless/idle_frames.rs의 poll 관례를 재사용하여 explicit wl_display.sync + prepare_read/poll을 도입한다. 연결 성공 이후 두 단계가 공유하는 5초 monotonic deadline, EINTR 시 남은 시간 재계산, HUP/ERR/flush failure fail closed. mutation은 단 한 번 전송하며 timeout은 성공/실패의 확정 증거가 아니므로 자동 재시도 없음. 기존 control-unavailable JSON, version 검증, display/env 제약 및 권한 계약 유지. 새로운 의존성 없음.

범위: Connection::connect_to_env의 socket connect 자체는 기존 구현 그대로이며 backlog가 가득 찬 상황의 connect timeout까지 보장하지 않는다. dispatch_pending의 한 호출 내부를 preempt하지도 않는다. Rust test는 실제 UnixStream pair의 silent peer, 실제 wl_callback done + 두 번째 silent callback, disconnect를 사용. 컴파일 환경 부재로 미실행. Linux poll/Unix socketpair smoke 별도 수행 예정/기록은 PR comment 참조. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml group_control_client::tests
```

## `GROUP-CONTROL-TARGET-RESOLUTION` — 창/그룹 명령 대상의 단일 관측 해석

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. navigate/relocate는 대상마다 window_marker를 호출하므로 stack.workspace_of/is_minimized의 선형 position 탐색을 반복하고, 그룹 멤버의 minimized와 group hash를 다시 계산한다. inventory가 이미 사용하는 group_inventory를 재사용하여 동기 명령 하나의 immutable stack snapshot에서 marker를 해석한다. Group 없는 경우 minimized map도 만들지 않는다. 동일 marker tuple 및 source workspace 필터, 모든 후보 중 정확히 1개만 수락하는 규칙, stale-session/lock/busy/rate-limit/auto-restore/실제 이동 검증 모두 유지. 영속 캐시/새 프로토콜/외부 코드 없음. #1546 검색 scorer 및 #1553 shell dispatch와 별개.

검증: 독립 V8 tuple/lookup 모델 4개 규모 × 9개 workspace, 5408 marker tuple 모두 동일. 4096-window 첫 workspace 기준 모형의 row 방문/lookup 카운트 4213192→9216; 모델 계측이며 실제 Rust 성능 수치 아님. 단순 충돌, 누락, 다른 workspace, 그룹 생성/해제, minimize/restore, 이동 후 marker 갱신을 실제 Rust TestServer fixture로 추가(미실행). 기존 inventory marker/hash 동등성 테스트 유지. cargo/Qt/Wayland 없음, Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml target_resolution_rejects_collisions_and_preserves_exact_identity
cargo test --locked --manifest-path compositor/Cargo.toml
```

## `GROUP-QUERY-OBSERVATION-INDEX` — 검색·카탈로그 요청의 그룹 관측 재사용

기존 검색은 각 창마다 그룹 멤버십을 순회하고, 동일 그룹의 외부 ID/최소화 상태 및 정렬 해시를 반복 계산했다. 카탈로그 역시 각 그룹 항목과 대표 창의 marker를 다시 구했다. 이번 변경은 동기 읽기 요청 한 번에만 유효한 참조 인덱스를 사용한다. 그룹이 없는 경우 전체 stack의 hidden map은 만들지 않고, workspace 전용 카탈로그에는 그룹 인덱스 자체를 만들지 않는다.

완전한 foreign identity가 없는 그룹의 raw membership은 유지하므로 ungrouped 검색에 잘못 나타나지 않는다. 기존 group marker 정렬/해시와 window marker tuple, 검색 점수/페이지 순서, hidden/groupVisible/groupSize 정책을 유지한다. marker 충돌 시 peer cache의 기존 marker key 의미도 유지한다. 새로운 전역 캐시나 무효화 이벤트는 없다. 변경은 검색/카탈로그 읽기 경로이며 #1596의 실행 요청 lookup 및 #1546의 token scoring 변경과 별개다.

검증: 독립 V8 모델 400개 합성 상태에서 261,790개 filter 결과 일치, group identity 관측 횟수 384,931→27,059. 이는 모델 관측 횟수이며 Rust wall-clock benchmark가 아니다. Rust 회귀는 32×32 그룹과 마지막 멤버 identity 누락, 비그룹 창, 원래 그룹 marker 비교를 추가했다. 이 환경에는 Rust/Wayland 런타임이 없어 실제 cargo test 및 통합 검증은 CI에 남긴다.

## `GROUP-RESTORE-SUSPEND-DEADLINE` — Auto restore: suspend-inclusive intent lease

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 Job expiry는 Linux std::time::Instant (CLOCK_MONOTONIC)의 active time에만 의존하므로 suspend 동안 6s poll lease와 30s 전체 기한이 정지한다. [Linux clock_gettime](https://www.man7.org/linux/man-pages/man2/clock_gettime.2.html), [rustix 1.1.6 ClockId](https://docs.rs/rustix/1.1.6/rustix/time/enum.ClockId.html). 기존 rustix dependency의 time feature만 활성화. RestoreClock의 BOOTTIME은 expiry, Instant는 500ms polling/700ms 동일 window identity stability에 각각 사용한다. Suspend가 stability의 증거가 되지 않으며, polling 검증 중 profile/readiness I/O가 기한을 넘기면 restore 전에 다시 거부한다. main event-loop expiry도 동일 clock. 명시적 cancel, workspace/epoch/profile equality, rate-limit, launches/placement 정책 변화 없음. 이미 시작한 앱을 자동 종료하지 않는다.

독립 dual-clock 모델 49007 active/suspend 조합 검증, 기존 24500 조합의 lease expiry와 차이. 실제 Rust 테스트에 suspend 단독 경과, stability, lease 1ns 경계 추가. Rust compiler/Wayland/headless 없음으로 미실행; 실제 suspend 테스트 아님. 외부 의존성 신규 추가 없음, Cargo.lock의 rustix 1.1.6 유지. Draft.

## `GROUP-SESSION-READ-GENERATION` — 스냅 그룹 복원 파일 읽기 세대 검증

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 load는 O_NOFOLLOW/O_NONBLOCK 이후 regular file 확인을 했지만 open 이전에 이미 알려진 special inode를 거부하지 않았으며, 열린 inode의 읽기 중 변경/경로 교체를 검증하지 않았다. 이 파일은 compositor의 동기 group inventory/restore/auto-poll에도 사용된다. preflight lstat regular/size, O_PATH|O_NOFOLLOW로 metadata-only pin, regular/generation 검증 후 /proc/self/fd의 원 inode만 I/O reopen, reopen 및 decode 이후 dev/ino/len/mtime/ctime 검증과 pathname re-observation을 추가한다. atime은 읽기 자체가 변경할 수 있으므로 제외. 동일한 valid TOML/encoding, 32 KiB read bound, symlink 거부 및 기존 save 계약 유지. atomic rename이 완료된 다음 독립 load는 정상 수락한다. 새 의존성 없음.

한계: 마지막 검증 직후 변경되거나 동일 UID가 metadata/content를 직접 공격하는 경우를 완전히 차단하는 보안 트랜잭션은 아니다. path check/open 사이 교체도 O_PATH pin만 이루어지므로 검증되지 않은 특수 inode를 I/O open하지 않는다. Linux procfs가 필요하다. read 결과 세대 검증만 개선. 실제 Rust regression은 기존 save/load와 교체 inode, in-place size change, directory/socket/device 거부 포함, Rust 미실행. 실제 Linux 독립 smoke 결과는 PR comment에 기록. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml group_session::tests
```

후속 self-review: 기존 O_NONBLOCK만으로는 device open side effect를 방지할 수 없으므로 [open(2) O_PATH](https://man7.org/linux/man-pages/man2/open.2.html) 및 [rustix OFlags](https://docs.rs/rustix/1.1/rustix/fs/struct.OFlags.html) 계약에 맞춰 pinned read로 전환했다. 실제 Linux smoke 추가 결과는 PR comment. Rust regression: pin 이후 경로가 symlink로 교체되어도 원 inode만 reopen, symlink/device metadata-only pin 후 I/O reopen 거부. Rust 미실행.

## `LAUNCHER-FOCUS-TRANSACTION` — 앱 보관함 포커스 트랜잭션

기존 focusEntry는 모든 요청을 Qt.callLater로 지연하고 index만 캡처했다. 검색 결과 갱신·메뉴 열기·포커스 변경 사이에 다른 앱에 초점을 줄 수 있다. 생성된 delegate는 즉시 이동하며 아직 생성되지 않은 delegate만 소유 Timer 1회로 재시도. 현재 페이지, 표시 여부, 메뉴, 모델 참조, 앱 ID, 인덱스, 원래 포커스 소유자 검증 후 이동. 새 검색과 탐색/모델 변경에서 요청 취소. 실제 클릭/탭 포커스는 grid.currentIndex와 일치시키며 좌우 방향은 RTL 시 반전. 기존 Qt 키보드 회귀에 stale 요청과 연속 탐색 추가. 로컬 Qt 런타임 부재로 실제 QML 실행 및 시각 계측 미완료.

## `LAUNCHER-INCREMENTAL-INDEX` — Launcher current-generation index rebuild

Base 4068742b6841770d66a9997b00be68399993202e. LauncherCatalog is the per-engine singleton introduced by #358/#517; its binding rebuilds every derived search field whenever DesktopEntries or metadata changes. #750/#1040/#1582/#1394 optimize different normalization/ranking paths. Reuse previous normalized derivatives when exact normalized name/search are unchanged, while still observing every live name, generic name, keywords, category and visibility field. Always use current entries/categories, return a new sorted array and create a new ranker (old LRU does not survive). No persistence, locale shortcut or lazy first-search work. Cache only one current map (same records already in the published index), at 256–4096 input apps; outside this range discard it and take the old path. All cached generations therefore share the same mask/recovery mode. Removed apps are not retained in the builder.

#### Evidence

V8 evaluated the full production files fetched at the fixed revision. UTF-16 FNV-1a d4ffedb8 -> bb85d362 (tested code), 666b8533 (comment clarification only). 63 catalog transitions at 0/128/255/256/257/512/1500/4096/4097 apps, 9 queries per transition, record values, order and current entry identity matched. Included replaced wrappers, changes to keywords and category, visibility, special ID, reversal and removal. Existing tests plus one added regression executed in the same V8 isolate using strict assertion and mutable export adapter, 68/68 passed (not full Node/Qt test runner). Original lacks builder, new regression fails on baseline.

101 alternating pairs, each sample one index build; new builder each first-index sample, prime outside timing for one-change and all-change; Date.now 1ms resolution. Synthetic multilingual metadata, not physical UI or system cold/warm:
| Count / phase | baseline p50/p95/p99 ms | candidate p50/p95/p99 ms |
|---|---|---|
| 512 first index | 7 / 9 / 10 | 8 / 10 / 11 |
| 512 one change | 7 / 8 / 9 | 2 / 2 / 3 |
| 512 all change | 8 / 10 / 16 | 8 / 11 / 15 |
| 1500 first index | 22 / 26 / 30 | 22 / 26 / 26 |
| 1500 one change | 21 / 23 / 25 | 5 / 6 / 6 |
| 1500 all change | 25 / 30 / 39 | 26 / 29 / 31 |

First build has bounded map overhead (512 fixture ~1ms median, 1500 unchanged); all-change workload can also cost slightly more. Gain is for sparse catalogue changes, not the original login loading time. Reproducible Node benchmark included. Qt binding/real DesktopEntries integration and readiness timings unverified; Draft pending actual CI. No end-to-end claim.

## `LAUNCHER-PREFIX-BRANCH-CACHE` — 런처 캐시 분기 검색 — 2026-12-10

기준 `1199a3e6a600bcc38a12ead63092616beeb23bd9`. 기존 createRanker는 최근 16개 결과를 LRU로 유지하지만 직전 uncached 검색의 direct subset만 보유한다. 캐시 hit 뒤 다른 접두사를 입력할 경우 이미 증명된 후보를 잃는다. 해결: 기존 16개 LRU entry의 값에 제한된 direct scan snapshot을 보존. 같은 category, ASCII 단일 단어의 prefix 관계에서만 가장 작은 후보를 사용한다. 과거 결과가 아닌 tierOf의 direct matched rows만 저장한다. typo, compact/acronym, 한국어/키보드 복구는 항상 기존 full index로 처리한다. 비선택적(>1024 rows) snapshot은 추가 저장하지 않아 참조 최대 16×1024개(직전 snapshot은 기존처럼 하나). 새 index 생성 시 새 ranker이며 전역 cache 없음. 기존 결과의 공유 identity, LRU, ordering 유지.

#### MIT 비교
[quick-lru](https://github.com/sindresorhus/quick-lru/blob/651b51f02e3bae95918c51d8f4fd4fb5d8effda2/index.js) 및 [MIT license](https://github.com/sindresorhus/quick-lru/blob/651b51f02e3bae95918c51d8f4fd4fb5d8effda2/license) 실제 소스를 확인. 두 generation Map, rotation/promotion은 strict 16-entry 상한과 다르므로 전체 코드를 이식하지 않았다. 기존 프로젝트 Map LRU 구조에 자체 prefix snapshot을 추가; 외부 신규 코드·라이선스·의존성 없음.

#### 검증
- tests/test_launcher_logic.js 실제 본문을 V8 Function에서 vm context 및 Node assert/test 대역으로 실행: 기존 67/70 (backspace work expectation 변경 및 신규 두 work regression RED), 후보 70/70, 8595 assertions. Node runner/Qt 미실행.
- 5006개 앱, category/한글/복구/IME/분기 포함 1600 seeded queries: 기준 ranker, 후보 ranker, stateless ranked 순서·tier·ID 완전 일치.
- 분기 시퀀스 tierOf calls 38175→15708. 21 paired samples (2 warmups), 10 fresh ranker sequences/sample, V8 Date.now 1ms resolution. 결과 검사는 타이밍 밖에서 수행. p50/p95(ms), 기존→후보: branch 227/257→167/205; selective 33/38→33/46; broad 107/132→106/124; miss 126/146→131/144. Raw `{"branch":[[233,231,227,228,245,301,235,202,209,211,251,246,214,208,202,257,196,205,194,209,230],[163,174,186,178,172,209,182,150,167,151,168,172,164,176,159,151,167,205,148,155,148]],"selective":[[31,33,38,35,34,31,34,30,35,31,30,30,35,36,33,33,32,38,36,32,33],[31,46,51,34,31,31,33,32,29,29,32,31,35,41,33,33,33,34,42,40,39]],"broad":[[128,107,95,109,97,102,118,121,108,97,100,89,93,140,112,107,101,125,132,107,95],[100,110,95,96,137,95,106,110,104,119,108,110,105,92,120,103,123,117,93,99,124]],"miss":[[140,140,122,124,126,133,125,122,134,124,125,126,124,126,127,146,151,127,122,125,123],[154,140,136,130,122,131,122,125,131,126,132,144,133,122,134,138,142,135,120,124,127]]}`.
- 합성 catalog, JS 검색 경로만 측정. UI/Qt frame time 및 실제 앱 설치 수의 일반화 아님.
- 재현 `node --test tests/test_launcher_logic.js`. CI와 전체 checkout은 별도 검증 필요.

## `LAUNCHER-PREFIX-RANKING` — Launcher incremental literal ranking

Base `8c1df618aee53ad01af8330087ff28e29db6db86`. `createRanker` caches the last 16 exact queries, but each unique prefix scans the full catalog. Keep only the direct matching records of one nonempty normalized ASCII alphanumeric word, for catalogs >=256. On longer prefix and unchanged category, use the preceding direct subset. Direct exact/prefix or single-word substring matching is monotone under suffix addition; ASCII word has no Korean initial/key-layout path. Crucially never narrow using recovered output; `recoverNameForms`, `recoverKoreanApps`, `recoverApps` always get full original index. Backspace/non-prefix/category/multiword/IME changes take full path. Existing exact LRU and catalog replacement lifecycle preserved. One extra array of references bounded by current catalog size, no persistent index.

#### Measured V8
Executed the actual repository LauncherLogic.js (47,932 JS characters) and exact candidate (48,931) in isolated V8, 5,005 apps, 1,376 differential comparisons (mixed normalization, Korean, recovery, category, random edits). All equal. 25 fresh rankers × 7 unique query steps, 7 measured rounds after warmup, Date.now() ms:
| case | baseline median | candidate median |
|---|---:|---:|
| selective | 249 | 74 |
| broad | 229 | 219 |
| no match | 574 | 354 |
Raw baseline/candidate:
- selective [260,251,247,248,247,261,249] / [74,74,73,75,74,85,82]
- broad [212,225,235,229,226,238,232] / [207,221,218,233,227,219,209]
- miss [555,580,543,574,589,573,581] / [339,341,364,354,360,348,354]

Actual search logic, synthetic catalog, not Qt input-to-frame latency. Includes ranker creation but excludes index construction equally. Broad queries have little benefit, not claimed universal. Reproduction: git show 8c1df618aee53ad01af8330087ff28e29db6db86:companion-shell/LauncherLogic.js > /tmp/launcher-base.js; node tests/benchmark_launcher_prefix.js /tmp/launcher-base.js. Regressions appended to existing tests/test_launcher_logic.js (tierOf call counts and output equality). Existing app catalog cache PRs can integrate the previous-direct state with their separate LRUs. Draft until Qt/CI.

## `SEARCH-KEY-IDENTICAL-NFC` — Shared Unicode search key: skip identical final NFC

Base cd6e95371edb592c25500a3e45a91b89a428ec21. NotesStore and ReaderStore share search_key. Existing ASCII path unchanged. For exact str inputs, normalize NFC, casefold, then if folded equals the already-NFC input, the second NFC is an identity operation and can be omitted. If it differs, retain the exact final normalization, including casefold expansions and combining order. String subclasses use the old normalization sequence. No new cache, index, storage or schema change; no change to original content, search results or order.

#### Verification
Actual extracted search_key FNV-1a b03a8100 → 1a6d1dc7, matches_terms 331f603a. CPython 3.13.5: all 1,114,112 code points (including surrogate Python strings), 20,000 seeded mixed Unicode sequences and one subclass comparison equal. 1,134,113 total. A real temporary SQLite 3.46.1 DB fixture used the shipped schema/indexes, unchanged PrivateStorageIdentity/private_path, transaction, _read_rows, _article_filter, article_page and matches_terms bodies; initialization reconstructed outside timing. 1,000 articles across two feeds, 100 matching, requested offset clamped to zero, exact page results on every sample. 101 alternating warm pairs, 4 warmups, perf_counter_ns. Final candidate:
| 1,000 article body query | baseline p50/p95/p99 (ms) | candidate |
|---|---|---|
| Korean, 7,750 chars per body | 69.2108/75.4390/92.3141 | 58.2617/63.9404/72.2659 |
| Mixed, 5,760 chars per body | 92.4538/106.7085/119.4116 | 93.5324/100.9773/105.4925 |

Korean p50 15.8% reduction (1.19x), mixed p50 ~1.2% slower; initial unguarded candidate had noisy higher mixed p99 and was not selected. No general mixed-text acceleration claim. No cold cache/GUI/user-ready time claim. Reproducible full ReaderStore benchmark and exact Unicode regression added. Full repository CI pending.

## `SHORTCUT-PROFILE-TRUTH` — 실제 세션 단축키 안내

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. [Windows 공식 단축키](https://support.microsoft.com/en-us/accessibility/windows/keyboard-shortcuts-in-windows)는 Ctrl+Shift+Esc 작업 관리자, [macOS 접근성 확대](https://support.apple.com/en-ca/guide/mac-help/mchl779716b8/27/mac/27)는 키보드 확대 접근을 문서화한다. Marshmallow는 생성 프로필에 이미 작업 관리자와 확대 초기화 키를 제공하지만 안내에서는 빠져 있었다. Niri의 최신 버전은 release-only modifier binding을 지원할 수 있으나 현재 Marshmallow 생성기는 그 바인딩을 작성하지 않는다. 이 PR은 실제 생성된 구성만 안내한다.

- Niri에서 Super 단독 앱 보관함 항목 제거, 사용자 정의 chord 유지.
- 생성된 작업 관리자 opt-in marker를 shell.sh에 export하고 미설치 프로필에서는 unset. 기존 세션은 marker가 없으면 표시하지 않는다(프로필 재생성 필요).
- 기존 magnifierAvailable marker와 실제 backend 조건으로 Hyprland Super+Alt+0 안내.
- 기존 KWin/Plasma·구형 프로필 호환 정책 및 실제 실행 바인딩 변경 없음. 이 PR은 수동 편집한 compositor 설정 introspection을 제공하지 않는다.
- 기존 검색, 스크린 리더 및 keycap에 같은 catalog를 제공한다.

검증: 원격 main JS를 V8에서 실행해 새 테스트 2개 모두 RED, 후보 2/2 GREEN (199 assertions; optional backend 96조합 × 2). Node 정식 테스트와 생성 프로필 및 QML 회귀를 추가했다. 전체 clone DNS 실패로 실제 Python 생성/Qt/Wayland 및 전체 suite 미실행. Draft.

## `SWITCHER-PRESS-IDENTITY` — 전환기 카드의 누름 소유권과 좁은 화면 제목

기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 #1414 탐색 버튼과 #1388 도크 ID 변경은 별도이며 native switcher의 ListView delegate 경로입니다. Qt [TapHandler](https://doc.qt.io/qt-6/qml-qtquick-taphandler.html)와 [ListView](https://doc.qt.io/qt-6/qml-qtquick-listview.html)의 delegate 수명, passive grab을 참고합니다. 기존 switcher가 창의 생존·세대는 검증하지만 release 때의 modelData를 선택하므로 press의 목록과 identity가 보존되지 않습니다. 누름 시 row, 목록 참조, presentationRevision을 캡처, 목록 재구성 또는 delegate 재할당/취소 시 실행하지 않습니다. 접근성 직접 press와 키보드 commit은 기존대로 현재 선택을 사용합니다. 일반 metadata 변경으로 frozen rows가 보존되면 정상 press도 보존됩니다. 짧은 화면에서 workspace/output이 이름을 가리는 문제는 제목 우선(컨텍스트 후행)으로 해결합니다. 48px 슬롯/기존 모션 유지.

V8 생산 JS의 기존/신규 테스트 본문 16개, 30872 assertion 통과. 2~64개 창 모든 누름/제거 조합 89439개에서 기존 release target만 검증하면 모두 허용되지만 후보는 모두 취소. 실제 Qt delegate 재사용을 입증한 수치가 아니라 의도 경계의 조합 검사. 실제 mouse press/release 사이 membership 변경 및 fresh tap Qt 회귀 추가, Qt/Wayland 실행 미확인. 실기기 touch/키보드/접근성, 가로·세로, 축소/확대 글꼴, RTL, reduced motion 검증 필요.

자체 리뷰 후 delegate의 JS wrapper 동일성에 의존하지 않도록 ID/appId/revision 값 캡처로 보완하고, 취소 상태는 card 자체에 보관해 초기 modelData 할당에서 미생성 child 접근을 피했습니다. Qt 회귀에서 실제 press capture가 발생했는지 먼저 확인합니다.

## `TEXT-BOUNDED-WORK` — Text transforms — duplicate keys and bounded preview

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 동일 원본 문자열은 NFC/casefold·숫자 run·padding·원본 tie 모두 동일하므로 한 번만 정렬하고 multiplicity만큼 복원할 수 있다. 128줄 이상에서 64개 균등 표본 중 고유값 48개 이하일 때만 counts map을 구축한다. 일반 unique 입력은 기존 경로. 오판하더라도 출력에는 영향 없음. 미리보기의 regex는 2000 UTF-16 unit + CRLF 확인용 1 unit까지만 실행. 최종 surrogate/CRLF 보호와 20개 줄바꿈 계약 유지. 외부 코드/의존성 추가 없음.
#### 검증
격리 V8에서 production 원본과 후보를 실행. 새 테스트 RED 2 fail → GREEN 4/4. 5000개 자연 정렬 case와 10000개 경계 preview case exact; 중복 정렬 normalize 12000→4회. preview regex 입력 최대 2001 unit. 5 paired samples/warmup, Date.now ms, checksum equality. 아래 수치는 산술/문자열 처리 벤치이며 전체 GUI/렌더링은 아니다. 작은 입력과 일반 고유/혼합 중복 입력의 비용도 기록한다. Node API 대역으로 테스트 본문을 실행했으며 전체 Node/Qt CI는 대기.
```json
[
  {
    "method": "naturalLineSort",
    "name": "duplicate-heavy",
    "n": 12000,
    "reps": 35,
    "pairs": [
      [
        1665,
        46
      ],
      [
        1696,
        48
      ],
      [
        1647,
        46
      ],
      [
        1686,
        43
      ],
      [
        1689,
        46
      ]
    ],
    "median": [
      1686,
      46
    ]
  },
  {
    "method": "naturalLineSort",
    "name": "blank-heavy",
    "n": 60000,
    "reps": 12,
    "pairs": [
      [
        1358,
        81
      ],
      [
        1334,
        82
      ],
      [
        1347,
        74
      ],
      [
        1380,
        68
      ],
      [
        1456,
        71
      ]
    ],
    "median": [
      1358,
      74
    ]
  },
  {
    "method": "naturalLineSort",
    "name": "unique",
    "n": 5000,
    "reps": 35,
    "pairs": [
      [
        406,
        386
      ],
      [
        436,
        382
      ],
      [
        417,
        445
      ],
      [
        414,
        411
      ],
      [
        408,
        431
      ]
    ],
    "median": [
      414,
      411
    ]
  },
  {
    "method": "naturalLineSort",
    "name": "shuffled-unique",
    "n": 5000,
    "reps": 35,
    "pairs": [
      [
        835,
        800
      ],
      [
        861,
        871
      ],
      [
        827,
        846
      ],
      [
        844,
        840
      ],
      [
        896,
        823
      ]
    ],
    "median": [
      844,
      840
    ]
  },
  {
    "method": "naturalLineSort",
    "name": "moderate",
    "n": 5000,
    "reps": 35,
    "pairs": [
      [
        866,
        884
      ],
      [
        835,
        866
      ],
      [
        882,
        912
      ],
      [
        897,
        877
      ],
      [
        859,
        890
      ]
    ],
    "median": [
      866,
      884
    ]
  },
  {
    "method": "naturalLineSort",
    "name": "small",
    "n": 50,
    "reps": 2000,
    "pairs": [
      [
        315,
        307
      ],
      [
        311,
        325
      ],
      [
        315,
        353
      ],
      [
        321,
        338
      ],
      [
        340,
        324
      ]
    ],
    "median": [
      315,
      325
    ]
  },
  {
    "method": "previewText",
    "name": "no-break",
    "n": 100000,
    "reps": 10000,
    "pairs": [
      [
        815,
        18
      ],
      [
        817,
        18
      ],
      [
        808,
        19
      ],
      [
        877,
        19
      ],
      [
        838,
        21
      ]
    ],
    "median": [
      817,
      19
    ]
  },
  {
    "method": "previewText",
    "name": "far-break",
    "n": 100000,
    "reps": 10000,
    "pairs": [
      [
        802,
        18
      ],
      [
        805,
        20
      ],
      [
        799,
        21
      ],
      [
        792,
        21
      ],
      [
        834,
        18
      ]
    ],
    "median": [
      802,
      20
    ]
  },
  {
    "method": "previewText",
    "name": "short",
    "n": 7,
    "reps": 100000,
    "pairs": [
      [
        30,
        31
      ],
      [
        29,
        33
      ],
      [
        30,
        32
      ],
      [
        32,
        34
      ],
      [
        33,
        33
      ]
    ],
    "median": [
      30,
      33
    ]
  },
  {
    "method": "previewText",
    "name": "many-breaks",
    "n": 100000,
    "reps": 10000,
    "pairs": [
      [
        21,
        22
      ],
      [
        24,
        23
      ],
      [
        19,
        28
      ],
      [
        20,
        24
      ],
      [
        23,
        23
      ]
    ],
    "median": [
      21,
      23
    ]
  }
]
```
```sh
git show 6e0fc25924f6a6250a04f371ccce7c80951d0bc1:companion-shell/TextTools.js >/tmp/text-baseline.js
node --test tests/test_text_work.js tests/test_text_tools.js
node tests/benchmark_text_work.js /tmp/text-baseline.js
```

## `WINDOW-AUTHORITY-IPC` — 창 명령 권한 확인의 IPC 비용

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 일반 창 명령은 현재 대상의 ID/appId, capability, per-window permission만 검사한다. 기존에는 매 명령/배치의 다음 대상마다 전체 관측 스냅샷을 가져와 창 제목·출력·포커스·작업공간까지 생성했다. 새 window_authority 경계는 관측용 스냅샷을 절대 대체하지 않고, Hyprland/Niri/Wayfire의 현재 창 목록(및 Wayfire의 동적 메서드 목록)만 읽는다. 기존 normalize와 동일한 identity 추출, 중복 거부, 세션 epoch/후속 대상 재검증 유지. 작업공간 관련 명령과 Wayland 직접 프로토콜 백엔드는 기존 경로 유지. Hyprland 권한 조회가 urgency 관측 집합을 수정하지 않는 것도 부수적 개선이다.

16개 창 닫기의 실제 IPC 요청 수 (명령 자체 포함, 소스 및 fixture의 검증 목표):
| 백엔드 | 전체 스냅샷 | 권한 조회 |
|---|---:|---:|
| Hyprland | 80 | 32 |
| Niri | 64 | 32 |
| Wayfire | 80 | 48 |

`cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml --test window_action_cost -- --nocapture`
동일 바이너리의 기존 전체 스냅샷 경로와 후보 권한 경로를 실제 Unix socket fixture로 각 5회 교차 실행한다. 요청 수 및 16개 실제 dispatch, 중복 ID의 무변경을 assert하고 시간 원자료를 출력한다. 별개 빌드의 전체 시스템 벤치마크나 실기기 측정은 아니다. 로컬 Rust 환경이 없어 작성 시점 미실행; CI에서 실행한다.

## `WINDOW-MOVE-PRESS-INTENT` — 창 이동의 누름 의도와 작업 공간 세대

기준 a71d92b0f9588771014f91f1316386182dcb86b1. #1439 전환기, #1435 창 검색, #1463 Overview drag와 달리 Windows.qml의 창 관리 화면. 기존 layoutTarget은 이미 press-time snapshot이나 화면/기존 작업 공간/번호 이동은 release 때 선택한 대상을 재해석했습니다. [Qt AbstractButton](https://doc.qt.io/qt-6/qml-qtquick-controls-abstractbutton.html) pressed/canceled/clicked 수명, [Niri workspaces](https://niri-wm.github.io/niri/Workspaces.html)와 [Hyprland dispatchers](https://wiki.hypr.land/Configuring/Dispatchers/)의 opaque workspace identity를 참고. 선택한 창, 앱 ID, 출발 공간·출력, 목적지, 세션 epoch 및 capability가 변하면 보류한 누름 의도를 폐기합니다. A→B→A도 중간 관측에서 무효화. 명시적 번호 입력 Enter는 현재 입력의 새 의도. 출력 이동의 기존 active-workspace guard 및 daemon 검증 유지. 접근성/키보드/터치 영역 및 모션 토큰 유지. 새 런타임 파일 없음.

V8 생산 함수 직접 실행: 신규 회귀 19 assertion 통과. 9개 작업 공간에서 서로 다른 출발/누름 목적지/해제 목적지 504 조합: 기존 release-time validation 허용 504, 새 의도 일치 0. 실제 UI 조작 성공률이 아닌 정책 조합 검증. Qt mouse press/release 및 세션 교체 회귀 추가(미실행). Node/Qt 전체 CI, 실제 Wayland와 터치/키보드 검증, 기존 PR 통합 확인 필요. 관측되지 않은 동일 ID·동일 앱·동일 공간의 재사용까지 감지한다고 주장하지 않습니다.

## `WINDOW-QUERY-PLAN` — 창 검색 쿼리 계획 재사용 및 로딩 계측

기준 main: `c3181f59b5610884e5301485bf55f58224fda83a`. LauncherLogic.windowMatches는 입력 한 번에 모든 창을 조회하며, 기존에는 각 창마다 동일한 검색어의 Unicode 정규화, 초성/키보드 변환 및 단어 분할을 반복한다. 후보는 검색 호출 단위의 지연 쿼리 계획으로 이를 공유하고, 일치 행의 정규화된 제목/검색 필드를 순위 계산에도 재사용한다. 창 ID 중복 정책과 반환 객체 동일성, 순위, 초성/오타 복구, 빈 검색 결과는 유지한다. 영구 캐시나 UI 변경 없음.

실행한 격리 V8 비교 (실제 main과 후보 JS 전문, 1000개 합성 행, 22개 쿼리, 개별 행 22000건 및 순서/객체 동일성 비교). 동일 프로세스에서 3회 준비 후 101회 교차 측정, 5개 쿼리/샘플, Date.now 밀리초 해상도. 원격 CI/Qt 및 물리 Wayland 미실행. 이 수치는 워밍된 JS 검색 CPU 구간이며 콜드 스타트나 화면 준비 지연이 아니다.

```json
{
  "cases": 22000,
  "rows": 1000,
  "queries": 5,
  "samples": 101,
  "clock": "Date.now milliseconds, V8 isolated",
  "before": {
    "p50": 42,
    "p95": 49,
    "p99": 54,
    "min": 32,
    "max": 56
  },
  "after": {
    "p50": 22,
    "p95": 27,
    "p99": 29,
    "min": 17,
    "max": 31
  }
}
```

재현 (Node 고해상도 시계 및 원시 샘플 포함):

```sh
git show c3181f59b5610884e5301485bf55f58224fda83a:companion-shell/LauncherLogic.js > /tmp/mm-baseline-launcher.js
node --test tests/test_launcher_logic.js tests/test_window_query_plan.js
node tests/benchmark_window_query_plan.js /tmp/mm-baseline-launcher.js
```

전체 로딩 100배는 검증되지 않았다. 독립 Wayland에서 compositor ready → shell first interactive frame, 기본 앱 실행 → 입력 가능 및 데이터/이미지 준비, 페이지 요청 → Loader 및 첫 프레임/입력, 검색 → 최종 모델, 서비스 요청 → 실제 준비를 각각 같은 조건의 cold/warm으로 측정해야 한다. 기존 shell_smoke의 IPC 관측은 첫 실제 present가 아니며 20ms 폴링 오차를 포함한다. GPU/디스크/메모리 및 기존 기능 회귀도 별도 측정한다. 기존 #517, #635, #753, #831의 캐시·목록·혼합 초성 작업과 동일 구현은 아니나 LauncherLogic 공유 파일 병합 검토 필요.

#### 추가 격리 비교

동일한 5개 검색어 및 101회 교차 반복, 합성 창 20개(20번 검색 세트/샘플): p50/p95/p99 19/23/26→10/15/17ms. 100개(5번 검색 세트/샘플): 24/33/38→12/17/19ms. V8 밀리초 시계, 서로 다른 배치 크기 간 직접 비교 금지. 신규 테스트 3개는 V8에서 node:test/assert의 최소 대역으로 실행해 원본 2통과/1실패(계획 함수 부재), 후보 3통과. 실제 Node 러너와 Qt CI 미실행.

main 갱신 `892e4ed962b5922ae6c96242820e1a71bf5a1b0f`의 변경 8커밋은 컴포지터 영역으로 검색/측정 대상 4개 기존 파일의 blob이 불변이다. 따라서 실험 기준 소스는 동일하다.

#### 계측기 보강

동일 harness의 공통 4개 화면을 양쪽의 `pageLoadState`로 비교한다(기본). 구 버전 호환용 `--endpoint pageState`를 명시할 수 있으나 두 기준을 섞지 않는다. 100회 미만의 p99는 null(속도비도 null), 100회 이상은 nearest-rank 및 원시 표본 수와 함께 보고한다. 표본 100개도 충분한 신뢰구간을 보장하지 않는다. `--runs 100 --repeats 10`은 각 리비전 100회 독립 프로세스와 화면별 반복 1000회로, OS 페이지 캐시를 초기화하지 않아 진짜 cold boot 측정은 아니다.

```sh
python3 -B tests/test_shell_latency.py
python3 -B tests/benchmark_shell_latency.py --baseline ../mm-baseline --candidate . --runs 100 --repeats 10 --poll-ms 10 --endpoint pageLoadState
```

`pageLoadState`도 Loader 준비일 뿐 물리 화면의 입력 가능·첫 present는 아니며, 10ms 폴링과 IPC 실행을 포함한다. `startupIpc` 역시 실제 바탕 화면 준비가 아니다. 100배 목표의 검증에 그대로 사용할 수 없다.

#### 통합 검증
Marshmallow WSL의 합성 창 1,000개에서 검색 6회 묶음을 101회 교차 측정했습니다. 중앙값은 23.927ms에서 11.872ms, p99는 27.755ms에서 15.307ms로 줄었습니다. 양쪽 결과의 순서와 원본 행 참조는 일치했습니다. 독립 Wayland 화면 준비 시간은 측정하지 않았습니다.

## `WINDOW-REQUEST-TRANSACTION-BOUNDARY` — 창 명령의 등록·완료 경계

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. [Qt QML signals](https://doc.qt.io/qt-6/qtqml-syntax-signals.html). #1502는 사용자 press/release에서의 창 이동 intent, 본 변경은 StandaloneWindowMonitor가 검증된 명령을 daemon에 전달할 때의 별도 경계다. 기존 send()는 pending을 먼저 공개하고 후속 필드에 접근하며 연결 세대도 그 뒤에 읽는다. 동기적인 signal handler가 연결을 교체하면 새 epoch를 이전 target에 붙일 수 있다. clearPending()도 pending=0을 먼저 공개하고 다음 명령의 메타데이터·deadline을 덮을 수 있다.

비알림 객체로 등록·완료를 예약, 검증 당시 snapshot에 연결 세대를 고정한다. metadata/undo/timeout 게시 후 snapshot/slot/transport 일치 확인, 불일치 시 전송하지 않는다. 기존 radio 슬롯은 독립, 프로토콜 및 권한 동일. 완료는 이전 timer·metadata 정리 후 idle 공개; actionFinished는 예약 해제 후 발생. 정상 요청 및 별도 재시도 계약 유지.

검증: 실제 QML 함수 본문과 실제 StandaloneLogic 함수 V8 격리 실행 main 107/161 불일치 → 후보 161/161 통과. 창 닫기·작업 공간 전환·이동 각각 5개 속성 교체, 완료 중 재진입 및 새 요청 metadata/epoch. 실제 Qt Python fixture 2개 추가, Qt/전체 Node/Wayland/실기기 미실행. 기존 CI 대상. #1548과 같은 QML 파일이지만 수정 범위는 disjoint.

## `WINDOW-RULE-CONFIGURE-OWNERSHIP` — Window Rule Configure Ownership — 최초 창 설정과 실제 배치의 일치

기준 main `89803b18d0a8aba6cf74be668e802a0a3b59988d`. 기존 XDG initial configure는 당시 규칙의 size/maximized/fullscreen을 사용하지만 첫 buffer map은 최신 config/title/app_id를 다시 평가한다. 그 사이 reload나 metadata 변경이 오면 서로 다른 workspace/opacity/floating/size를 하나의 창에 섞을 수 있다. 클라이언트가 최초 configure 전에 maximize/fullscreen을 요청할 경우 explicit floating 또는 false rule도 이전 pending state를 제거하지 못했다.

- 최초 configure에서 RuleEffect snapshot을 저장한다. 매칭 없음도 명시적으로 저장하고 first map에서 consume. 다음 toplevel/새 configure는 새 snapshot. 최초 configure 이후 바뀐 metadata/rule은 현재 map의 이미 승인된 규칙을 변경하지 않는다. 따라서 app_id/title은 일반적인 XDG lifecycle대로 initial commit 전에 설정해야 한다.
- initial mode는 explicit floating > explicit fullscreen > explicit maximize > 남아 있는 client mode 순서. explicit false는 해당 mode만 거절, size는 normal일 때만 적용. superseded mode의 size 제거. 기존 mapped-window client 요청 처리와 workspace/opacity semantics 유지.
- 108개 mode 조합 unit regression 및 실제 XDG TestServer configure→reload→map, 다음 창의 fresh rule 적용 테스트 추가. 로컬 Rust/Cargo 부재로 실제 실행/컴파일 미확인. Draft CI 필요.

## `WINDOW-SEARCH-GROUP-TOKEN-CACHE` — Window search group token cache

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. #1546의 query token 계획과 main의 QueryGroups는 field 및 group marker 반복을 줄였으나 direct miss마다 같은 group의 peer max score를 재평가한다. query 하나의 group marker당 최대 8개 Option<u32> slot으로 max를 memoize (0도 cache hit). direct match가 존재하면 peer 함수 자체를 호출하지 않는다. 동일 marker의 최초 관측 group 선택을 유지하면서 peer fields 생성은 첫 direct miss까지 지연한다. 요청 단위 immutable cache, session/marker/정렬/페이지/Unicode/필터 계약 유지. 영속 캐시/외부 의존성 없음.

독립 numeric score oracle 105400 ranked rows, old/new 결과 모두 일치. 랜덤 행렬의 peer score visits 1097564→178739; 32 groups ×32 members ×8 token, 각 token 정확히 한 member가 match하는 합성 시나리오 226176→7296 (96.77% 감소). 이는 점수 호출 수, 실제 Rust elapsed latency 아님. 실제 Rust differential test 31 group sizes ×24 fixtures ×12 queries, zero memoization/direct-only assertions 및 15 paired release benchmark 추가 (Rust 미실행). 기존 필드/페이지/프로토콜 tests 보존. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml group_peer_cache_matches_reference_and_memoizes_zero
cargo test --locked --release --manifest-path compositor/Cargo.toml benchmark_group_token_cache -- --ignored --nocapture
```

## `WORKSPACE-MEMBERSHIP-BATCH-FRAMING` — Workspace membership batch framing

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. protocols/marshmallow-window-workspace-v1.xml: begin/done 사이의 전체 membership만 이전 snapshot을 대체한다. 기존 Option<Membership>은 idle/unavailable/malformed를 구별하지 않아 nested begin이 손상된 prefix를 지우고 suffix를 게시하거나, unframed member가 이전 move authority를 유지한다. 명시적 Idle/Reading/Unavailable/Invalid batch 상태, 오류 즉시 current 폐기, done 이후 새 정상 batch로 회복. 정상 부분 수신 중에는 기존 완전 snapshot을 유지하며 빈 유효 inventory도 보존한다. daemon의 기존 identifier/rows/workspace/4096 제한과 실제 compositor source validation 유지. 새로운 wire message/의존성 없음.

독립 상태 모델과 prefix oracle: 32768개 길이 5 event traces, 163840번 publication 비교 일치. 이전 방식은 28304 traces에서 oracle과 차이. Rust 실제 Feed 회귀 추가(미실행). 전체 Wayland/Rust 검증은 CI 대기. Draft.

## `WORKSPACE-OBSERVATION-BOUNDARY` — 작업 공간 복원과 출력 이동의 관측 경계

기준 main `8c1df618aee53ad01af8330087ff28e29db6db86`. 독립 셸/daemon의 실제 코드에서 두 가지 문제를 재현했다. (1) 대기 중인 창이 목표 작업 공간에 도착한 뒤 사용자가 원래 공간으로 되돌리면, 기존 큐는 원래 이동을 다시 실행할 수 있다. (2) 화면 이동 메뉴의 workspace ID는 출력 변경 후에도 같은 ID일 수 있는데 daemon은 기존에 출발/도착 ID만 확인했다. Niri/Hyprland의 작업 공간은 출력에 이동할 수 있다. [Niri IPC](https://niri-wm.github.io/niri/IPC.html), [Hyprland dispatchers](https://wiki.hypr.land/0.54.0/configuring/dispatchers/)의 별도 요청 경계를 고려한다.

도착 관측을 불변의 transaction 상태로 유지한다. ACK 이전의 도착도 기록하고, 다시 움직인 창은 사용자 소유로 간주하여 전체 복원을 중단한다. 화면 이동/배치 복원은 출발 및 목적 출력까지 daemon 요청에 담는다. 화면 이동만 대상 작업 공간의 active 상태를 요구한다. 일반 workspace 이동 및 ext-toplevel의 출력 없는 계약은 기존 경로를 유지한다. daemon이 실제 IPC를 보내기 직전에 최신 snapshot으로 검증하나, 별도 compositor IPC 자체는 원자적 compare-and-swap이 아니므로 관측 이후의 변화까지 막는다고 주장하지 않는다.

검증: main의 실제 restoreStep으로 도착 → 원래 위치에서 다시 move를 반환하는 상태를 직접 재현했다. 후보의 실제 JS 모듈 및 기존/신규 테스트 함수 16개를 V8 간이 assertion harness로 실행해 모두 통과했다. Qt 회귀 2개, Rust fake backend 회귀 1개 추가. Node/Qt 전체 suite, Rust compile/test, 실제 Niri/Hyprland·출력 hotplug는 이번 환경에서 실행하지 못했다. CI와 실세션 검사 필요. 외부 코드/의존성 없음.

## `WORKSPACE-RESTORE-DISPATCH` — 작업 공간 복원: 명령 게시 중 취소와 관측 보존

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 advance가 remaining을 제거한 뒤 pendingEntry/owner를 순서대로 게시합니다. 이 중 QML 동기 signal에서 stop() 또는 workspace snapshot 변경이 발생하면 pending 상태를 다시 생성하고 이미 폐기한 move를 보낼 수 있습니다. 기존 snapshot 검사에서 dequeue와 pending 사이에 대상이 잠시 빠지는 구간도 있습니다.

non-notifying dispatch gate와 candidate를 dequeue 이전에 보존. source/destination/session 관측을 신호에서 영구 폐기하고 각각의 게시 직후 및 backend call 직전 재검사. 이미 전송한 명령은 기존 ack owner 및 backend expected 계약 유지. finish는 상태 정리 후 idle을 게시하고 재진입을 방지. 외부 이동을 강제로 되돌리거나 재시도하지 않음. #1502 단일 창 버튼과 다른 checkpoint 복원 경로. [Qt synchronous signals](https://doc.qt.io/qt-6/signalsandslots.html).

V8 실제 production QML 함수 + WorkspacePresetLogic 3 tests/28 assertions, Qt Quick 회귀 2개 추가(미실행). 실제 Niri/Hyprland 및 Qt 검증 필요. restore 초기 UI 게시 및 backend 호출 이후 취소의 완전한 원자성을 주장하지 않음.

추가 자체 검토: restore 초기 publication도 동일 gate의 starting intent를 사용해 busy가 보이기 전의 재진입/stop과 transient source/epoch 변경을 영구 폐기합니다. 슬롯 조작도 publication 중 거부합니다. 추가 V8 회귀 포함 총 5 tests/86 assertions. Qt 실제 실행은 여전히 미확인.
