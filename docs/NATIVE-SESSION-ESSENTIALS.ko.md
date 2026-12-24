# 마시멜로 독립 데스크톱에 필요한 기능과 출시 전 확인 사항

2026-12-12 · [노트북 설치](LAPTOP.ko.md) · [컴포지터](COMPOSITOR.ko.md) · [로그인 프로필](SESSION-PROFILES.ko.md) · [기존 OS-01~60](MODERN-OS-FOUNDATION.ko.md)

**일반 로그인에 세션 제어와 잠금·절전 감시를 연결했습니다.** 실기기에서는 잠금 도구가 실제로 준비되는지, 덮개를 열었을 때 인증 전부터 모든 화면이 보호되는지 먼저 확인해야 합니다.

## 첫 통합에서 바뀐 항목

| 관련 번호 | 변경 내용 | 확인한 범위와 남은 일 |
| --- | --- | --- |
| 02~04, 13 | 일반 로그인도 시도마다 전용 관리 소켓을 생성합니다. 안전 모드 재시도는 이전 소켓을 재사용하지 않습니다. 셸 비정상 종료 시 같은 세션에서 최대 두 번 재시작한 뒤 복구 창을 요청합니다. | 가상 자식 프로세스로 시작·종료·실패를 검증했습니다. 다중 모니터의 설정 변경과 무응답 원복, 앱의 미저장 문서 확인은 남아 있습니다. |
| 05~08 | 자체 백엔드에서 기본 swaylock과 관리형 자동 잠금을 허용했습니다. 일반 로그인은 swayidle로 절전 전과 복귀 후 잠금 상태를 점검합니다. Rust 감시기는 별도 실행하는 실험 기능입니다. | 격리된 D-Bus와 대역으로 신호 경합·잠금 거부·준비 확인을 검사했습니다. 실제 PAM, 하드웨어 절전과 첫 프레임 보호는 미검증입니다. |
| 21~22 | 마시멜로 자체 잠금 화면에서 컴포지터의 잠금 확인 후에만 [화면 자판](../companion-shell/standalone/TouchKeyboard.qml)을 사용할 수 있습니다. 한글 두벌식, 영문, 숫자와 기호를 지원합니다. | 가로·세로 Qt 입력과 인증 상태 전환을 검사했습니다. 기본 swaylock과 일반 앱에는 이 자판이 표시되지 않습니다. |
| 29 | 모든 창이 최소화되어도 Alt+Tab으로 최근 창을 선택할 수 있습니다. 독점 키보드 레이어가 열리면 미리보기를 닫습니다. | [창 전환 회귀 검사](../compositor/src/input/switcher_tests.rs)에서 최소화, 선택 중 창 닫기, 독점 레이어 전환을 확인했습니다. |
| 47 | 독립 세션 제어 센터에 NetworkManager에 저장된 VPN·WireGuard 프로필을 표시하고 하나씩 연결·해제합니다. 프로필이 없으면 카드를 숨깁니다. 실패 이유를 한국어로 알리고, 인증 정보가 필요하면 배포판 네트워크 설정 도구를 안내합니다. | 사설 D-Bus의 모의 NetworkManager로 목록·연결·해제·인증 부족·거부·시간 초과를 검사했습니다. 실제 VPN 플러그인, 비밀 에이전트, 경로 변경은 미검증입니다. 제어 센터에서 프로필 가져오기·편집은 후속 작업입니다. 데몬은 `vpn-import`를 지원합니다. |
| 01, 20, 36, 52~53, 70 | 노트북 설치기가 한글 엔진과 앱별 의존성을 점검하고 내장 앱의 메뉴 항목을 관리합니다. Super+E는 요청을 보내기 전에 폴더 기본 앱, 설치된 파일 관리자, 내장 파일 앱 순으로 하나를 선택합니다. | 임시 사용자 환경에서 기존 메뉴·기본 앱 보존, 한글 경로, 갱신·제거·복원을 검사했습니다. 한글 엔진 설치는 사용자 몫입니다. Fcitx5가 실행 중이면 쓰는 법에서 설치된 엔진을 등록할 수 있습니다. |

자체 컴포지터와 Quickshell, Rust 데몬, 계산기를 가상 출력 두 대에서 함께 실행했습니다. 두 화면의 패널 열기·닫기, 앱 이동, 전체 화면·최대화, 작업 공간 변경, 종료를 확인했습니다. 이 시험은 DRM 기기나 로그인 관리자에 연결하지 않습니다.

## 누적 설치본 검사

[일회용 계정 검사](../tests/test_installed_candidate.py)는 같은 계정에 설치하고 갱신한 뒤, 이전 설치 상태로 복구하고 다시 로그인합니다.
설치와 갱신에는 같은 빌드를 쓰고 안내 문서에만 식별용 표시를 달리합니다. 다른 버전 사이의 이전을 검증하지는 않습니다.
같은 관리형 프로필로 헤드리스 Wayland에 두 차례 로그인합니다. 첫 로그인에서는 설치한 셸과 함께 실행한 시험용 화면에서
실제 앱 메뉴와 독의 동작을 코드로 호출해 앱 실행과 기존 창 전환을 검사합니다.
복구 전후에 파일 앱에서 **다른 앱으로 열기 → 이번만 열기**로 고른 앱에 문서가 한 번만 전달되고, 일반 열기는 원래 기본 앱을 사용하는지도 검사합니다.

[CI의 설치본 단계](../.github/workflows/folder-nested.yml)는 중첩 Super+E 검사와 빌드만 공유합니다.
[컴포지터 가상 머신 검사](../.github/workflows/compositor.yml)와 [기본 앱·MallowKit 검사](../.github/workflows/native-apps.yml)는 별도 작업입니다.
로그인 관리자, 실기기의 DRM/KMS·입력 장치, 실제 사용자 앱과 기기 간 전송은 이 검사로 확인할 수 없습니다.

## 최초 조사 기준

대상은 `marshmallow-compositor`의 실제 DRM/KMS 출력과 libinput, `MARSHMALLOW_COMPOSITOR=marshmallow`인 Rust 데몬, Quickshell 독립 셸입니다. 노트북과 키보드를 분리할 수 있는 터치 기기를 기준으로 삼았습니다. KDE와 타 컴포지터에서만 되는 기능은 제외했습니다. 배포판 서비스는 그대로 이용하고 마시멜로가 제공해야 할 진입점과 실패 처리를 적었습니다.

조사 기준은 `1781e5c0`과 조사 중 확인한 작업 트리입니다. 변경 중이던 출력·캡처·창 전환·런처·알림 코드를 포함합니다. **상태는 소스에서 확인한 범위**입니다. 실기기 합격이나 배포판별 지원을 뜻하지 않습니다.

**총 76개 항목**을 P0 31개, P1 42개, P2 3개로 분류했습니다. 최초 조사 당시 연결 10개, 조건부 15개, 부분 45개, 공백 6개였습니다. P0에는 이미 코드가 있어도 실기기에서 반드시 확인할 항목이 포함됩니다.

- **기존 코드를 먼저 연결할 곳**은 잠금·절전(05~08), 화면 변경과 복원(13~16), 런처의 내장 앱 등록과 파일 열기(52~53)입니다.
- **최초 조사에서 별도 진입점이 필요했던 6개 기능**은 VPN 관리(47), 인쇄·스캔 관리(51), 앱 설치·제거(55), 파일 공유(61), 계정·사용자 전환(63), 시스템·펌웨어 갱신(72)입니다. 배포판에 있는 도구를 열어 주는 방식도 가능합니다.

## 최초 조사 당시의 두 로그인 경로

| 항목 | 일반 로그인 · 우선 판정 기준 | 생성한 관리형 로그인 · 대조군 |
| --- | --- | --- |
| 진입 | [노트북 실행기](../laptop.py)와 [로그인 메뉴](../companion-shell/standalone/marshmallow-laptop-session)가 [세션 래퍼](../companion-shell/standalone/marshmallow-session.sh)의 `--native` 사용 | [프로필 생성기](../companion-shell/standalone/session_profile.py)에서 `marshmallow` 선택 후 생성한 `login.sh` 실행 |
| 시작과 복구 | [컴포지터 시작 보호](../companion-shell/standalone/compositor_start_guard.py) → 컴포지터 → [공용 셸 실행기](../companion-shell/start.sh) | [세션 감독 프로세스](../companion-shell/standalone/session_supervisor.py) → 컴포지터 → [독립 셸 실행기](../companion-shell/standalone/start.sh)와 셸 시작 보호 |
| 세션 제어 | 래퍼가 `MARSHMALLOW_SESSION_CONTROL` 소켓을 만들지 않음 | 감독 프로세스가 소켓을 제공. 기능에 따라 로그아웃·자동 잠금·절전·화면 변경의 다른 조건도 필요 |
| 자동 시작과 키맵 | `compositor.toml` 사용. 노트북 최초 설치 시 발견한 도구로 키를 구성하고 기존 설정은 보존 | `--no-autostart`로 컴포지터 목록 생략. 프로필에 지정한 단축키와 선택한 시작 앱 기능 사용 |
| 잠금과 절전 | 기본 잠금 제공자와 Rust 데몬의 백엔드 목록 불일치. 자동 잠금 감시도 로드되지 않음 | 관리 조건은 충족 가능. 기본 잠금 도구의 판정 및 외부 절전 감시의 백엔드 제한은 그대로 남음 |

**관리 소켓만 추가해도 모든 문제가 해결되지는 않습니다.** [셸의 명령 변환](../companion-shell/BridgeRequestLogic.js)과 [Rust의 세션 기능 판정](../companion-shell/standalone/rust/src/session_actions.rs)을 함께 확인해야 합니다. 환경 변수만 넣거나 지원 여부 검사를 생략하지 말고, 두 경로의 세션 소유권과 종료 절차를 통합한 뒤 실제로 작동하는 기능만 표시합니다.

## 먼저 진행할 작업

| 순서 | 작업 단위 | 다음 단계로 넘어가는 조건 |
| --- | --- | --- |
| 1 | 일반·관리형 로그인 시작과 종료 통합 (01~04, 11) | 안전 모드와 기존 설정을 유지하고 셸, 데몬, 자동 시작 앱을 중복 실행하지 않음 |
| 2 | 잠금 제공자 판정과 유휴·절전 연동 (05~09, 66) | 깨끗한 설치에서 잠금 성공을 확인하고 외부 화면도 인증 전까지 보호. 실패하면 잠겼다고 표시하지 않음 |
| 3 | 셸 장애 복구와 디스플레이 원복 (03, 12~16, 74) | 앱을 유지한 채 셸 복구. 화면 변경 확인을 놓치거나 외부 모니터를 뽑아도 조작 가능한 화면 유지 |
| 4 | 첫 연결과 첫 입력 (20~23, 36~37, 44, 52~54) | 새 사용자로 Wi-Fi 연결, 한글 조합, 터치 입력, 키보드 탐색, 파일 열기·저장까지 완료 |
| 5 | 회의·권한·백업과 배포 검증 (49, 60, 62~75) | 화면 공유 대상·중지·잠금 동작을 확인하고 업데이트 중단 및 개인 파일 복원 시험 완료 |

## 기능별 판정과 후속 진행 상황

최초 조사표에서 후속 PR이 갱신한 항목을 반영한 집계는 **연결 12개, 조건부 15개, 부분 49개, 공백 0개**입니다. 처음에 공백이던 6개 중 VPN(47), 인쇄·스캔(51), 앱 관리(55), 파일 공유(61), 계정(63), 시스템·펌웨어 갱신(72) 모두 일부 경로가 생겼습니다. 파일 공유는 이 기기에서 다른 앱으로 문서 한 개를 여는 화면과 공유 대상 CLI까지이며, 셸 공유 메뉴와 포털 공유는 아직 없습니다.

**P0**는 일상용 기본 세션으로 권하기 전 해결하거나 검증할 항목입니다. **P1**은 일반 사용자에게 필요한 다음 기능, **P2**는 기기나 용도에 따른 확장입니다. 기존 로드맵과 별도로 이 로그인 환경에 맞춰 순서를 매겼습니다.

**연결**은 해당 기능의 실행 경로가 있음, **조건부**는 선택 설정·도구·하드웨어 등이 필요함, **부분**은 사용자 작업의 일부만 연결됨을 뜻합니다. **공백**은 조사한 자체 경로에서 해당 동작을 찾지 못한 경우입니다. 오른쪽 열은 앞으로 확인할 합격 기준입니다.

### 로그인·복구·전원

| 번호 | 우선 | 사용자 기능 | 상태와 근거 | 완료 기준 |
| --- | --- | --- | --- | --- |
| 01 | P0 | 설치와 첫 로그인 | 조건부 · [설치기](../laptop.py)가 두 실행 파일과 셸을 설치. 로그인 메뉴 등록은 별도 | 새 계정에서 필요한 패키지와 세션 선택 방법을 안내하고 기존 데스크톱도 선택 가능 |
| 02 | P0 | 시작 실패와 안전 모드 | 연결 · [시작 보호](../companion-shell/standalone/compositor_start_guard.py)가 초기 실패 시 안전 모드로 한 번 재시도 | 잘못된 설정에서 한 화면으로 진입하고 원본과 실패 로그를 보존 |
| 03 | P0 | 셸·데몬 장애 복구 | 부분 · [데몬 재시도](../companion-shell/standalone/StandaloneWindowMonitor.qml)는 있음. [셸 자식 종료](../compositor/src/spawn.rs) 후 자동 복구 경로는 미확인 | 데몬과 셸을 따로 종료해도 기존 앱과 창 유지. 재시도 한도 후 복구 메뉴 표시 |
| 04 | P0 | 로그아웃·재시작·종료 | 부분 · [로그아웃](../companion-shell/standalone/rust/src/session_actions.rs)은 관리형 경로 우선, 비관리형은 `session logout --confirm`으로 logind에서 자기 세션만 종료. [종료·절전을 막는 앱 목록](../companion-shell/standalone/rust/src/session_end.rs)(`session-inhibitors`)을 [독립 셸 확인창](../companion-shell/Controls.qml)에 연결. 재시작·전원 끄기는 차단·지연·확인 불가를 구분하고 확정 직전에 `--check`로 재검사. 차단 앱이 없다고 문서 저장을 보장하지는 않음. [격리된 모의 logind 검사](../tests/test_power_confirmation.py)는 실제 전원 동작 없이 요청 여부만 확인. [기본 종료 키](../compositor/src/config.rs)는 관리 세션 로그아웃 확인과 즉시 비상 종료를 분리. [중첩 검사](../tests/test_quit_nested.py)는 실제 로그인 화면 복귀가 아닌 격리된 요청을 확인 | 저장 중인 앱을 확인하고 취소 가능. 확정하면 해당 세션만 끝나고 로그인 화면으로 복귀 |
| 05 | P0 | 수동 잠금과 인증 | 부분 · [기본값](../companion-shell/Config.qml)은 swaylock. [Rust 데몬](../companion-shell/standalone/rust/src/auto_lock.rs)은 자체 백엔드에서 설치된 swaylock을 사용. [PAM 잠금](../companion-shell/standalone/LockScreen.qml)은 선택형 | 기본 설정에서 단축키와 메뉴 모두 잠금. 모든 화면 보호를 확인하고 오인증 시 유지 |
| 06 | P0 | 자리 비움 자동 잠금 | 부분 · [셸](../companion-shell/shell.qml)이 관리 소켓 조건으로 감시기를 로드. 기본 0분. [Rust 자동 잠금](../companion-shell/standalone/rust/src/auto_lock.rs)도 제공자 제약 | 시간 설정 후 실제 유휴 때 한 번만 잠금. 직전 입력·동영상 재생·이미 잠긴 상태 구분 |
| 07 | P0 | 잠근 뒤 절전·덮개 닫기 | 부분 · [메뉴 절전](../companion-shell/standalone/rust/src/session_actions.rs)은 관리 세션에서 잠금을 확인한 뒤 요청. 자체 백엔드의 [swayidle 감시](../companion-shell/sleep_guard.py)는 절전 전과 복귀 후 잠금을 확인하고 필요하면 요청. [회귀 검사](../tests/test_sleep_guard.py)에서 감시가 실행 중이어도 잠금을 준비하고, 메뉴 절전이 진행 중이면 기존 잠금만 확인. [Rust 감시기](../companion-shell/standalone/rust/src/native_sleep_guard.rs)는 별도 실험 기능. 외부 절전을 늦출 수 있는 시간은 한정돼 잠금 실패 시 덮개 절전을 중단하지는 못함 | 메뉴·전원 키·덮개·외부 절전을 각각 시험. 실기기에서 복귀 첫 화면부터 모든 출력이 보호되는지 확인 |
| 08 | P0 | 절전·가상 콘솔 전환 후 복귀 | 부분 · [좌석 재활성화](../compositor/src/native_session.rs)에서 출력·입력 복구. 실제 시스템 절전은 별도 | 도킹 상태가 바뀌어도 인증 후 앱·키보드·포인터·터치가 복구되고 검은 화면에 갇히지 않음 |
| 09 | P1 | 유휴 화면 끄기·발표 중 유지 | 부분 · [유휴 억제](../companion-shell/standalone/IdleInhibitState.qml)와 [출력 전원 제어](../compositor/src/drm_probe.rs) 존재 | 전원별 어둡게·꺼짐·잠금 시간 구분. 발표 종료 후 억제가 해제됨 |
| 10 | P1 | 배터리·전원 모드 | 조건부 · [잔량 경고](../companion-shell/BatteryLogic.js)와 [전원 정책](../companion-shell/PowerPolicy.js). 자동 변경은 선택 | AC 전환, 배터리 부족, 시간 추정 불가, 배포판의 임계 동작을 구분하고 중복 절전 방지 |
| 11 | P1 | 자동 시작 앱 관리 | 부분 · [시작 앱 편집](../companion-shell/standalone/rust/src/desktop_apps.rs)과 [컴포지터 자동 시작](../compositor/src/spawn.rs)의 대상이 다름 | 앱별 켜기·끄기·실패 확인 가능. 재로그인 때 한 번만 실행하고 안전 모드에서는 생략 |

### 디스플레이·그래픽

| 번호 | 우선 | 사용자 기능 | 상태와 근거 | 완료 기준 |
| --- | --- | --- | --- | --- |
| 12 | P0 | 모니터 연결·분리 | 조건부 · [네이티브 출력](../compositor/src/native_session.rs)과 [창 대피](../compositor/src/shell/output_evacuation.rs)는 같은 GPU 기준 | 케이블 분리 시 창·패널·포인터가 남은 화면으로 이동. 재연결 후 조작 가능 |
| 13 | P0 | 화면 변경 확인과 자동 원복 | 부분 · [출력 제어](../companion-shell/standalone/rust/src/output_control.rs)는 관리 세션 제약 및 15초 확인 절차. Marshmallow 컴포지터는 여러 활성 출력 중 고른 한 출력만 바꾸고 원복하며, 다른 백엔드는 단일 활성 출력 제약 유지 | 일반 로그인에서도 변경 전 검사. 무응답·셸 장애·부분 실패 시 보이는 설정으로 복구 |
| 14 | P1 | 화면 배치·복제·주 화면 | 부분 · [자동 확장](../compositor/src/backend/mod.rs) 기반. 제어 센터에서 고른 화면을 다른 화면의 왼쪽·오른쪽·위·아래에 가장자리 맞춤으로 배치하고 15초 확인 후 유지·원복([출력 제어](../companion-shell/standalone/rust/src/output_control.rs), Marshmallow 컴포지터). 겹침·떨어진 화면·음수 위치는 거절. 복제와 주 화면 선택은 컴포지터에 설정 경로가 없어 후속 | 왼쪽·위쪽 배치와 발표용 복제를 선택하고 포인터 경계와 창 위치 일치 |
| 15 | P1 | 해상도·주사율·모니터별 기억 | 부분 · [출력 관리](../compositor/src/handlers/output_management.rs)로 모드 변경 가능. 제어 센터는 출력이 알린 모드만 15초 확인 절차로 선택(Marshmallow 컴포지터). 모니터별 기억과 [시작 시 적용](../compositor/src/output_config.rs)은 별도 제약 | 지원 모드만 표시하고 확인한 설정을 같은 모니터 재연결·재로그인 후 복원 |
| 16 | P1 | 혼합 배율·회전 | 부분 · [출력별 배율](../compositor/src/output_config.rs)과 [입력 변환](../compositor/src/input_mapping.rs) 구현. 제어 센터에서 출력별 배율·회전 편집(Marshmallow 컴포지터) | 내장 150%와 외부 100% 사이로 창 이동 후 글자·팝업·캡처·터치 좌표 일치 |
| 17 | P1 | 밝기·야간 색온도 | 조건부 · [밝기 키](../laptop.py)와 [야간 모드](../companion-shell/standalone/NightLightLogic.js)는 외부 도구와 감마 지원에 의존 | 미지원 출력은 이유 표시. 시간대 전환·절전 복귀·끄기 후 원래 색상 확인 |
| 18 | P2 | 하이브리드 GPU와 외부 포트 | 부분 · [패널 우선 선택](LAPTOP.ko.md)은 있으나 카드가 다른 출력의 동시 사용은 제한 | 연결할 수 없는 포트와 이유를 먼저 알리고 내장 화면 유지. 다중 카드 지원은 별도 검증 |
| 19 | P2 | 가변 주사율·HDR·색상 프로필 | 부분 · [VRR 제어](../compositor/src/backend/output_features.rs)는 조건부. HDR·ICC 일괄 설정 경로 미확인 | 실제 적용 상태와 지원 여부를 구분하고 실패 시 일반 주사율·SDR로 복귀 |

### 한글·터치·접근성

| 번호 | 우선 | 사용자 기능 | 상태와 근거 | 완료 기준 |
| --- | --- | --- | --- | --- |
| 20 | P0 | 한글 입력과 한영 전환 | 부분 · [입력 프로토콜](../compositor/src/state.rs)과 [Fcitx 환경](../companion-shell/standalone/marshmallow-session.sh) 지원. 노트북 첫 설정에서 발견한 Fcitx5만 자동 시작. [쓰는 법](../companion-shell/HangulInputNotice.qml)이 실행 중인 Fcitx5에 한글 엔진이 있는지 [확인](../companion-shell/standalone/rust/src/hangul_input.rs)해 알리고, 설치된 엔진은 누르면 지금 목록 맨 뒤에 추가(바로 되돌리기 가능). 설치돼 있는데 꺼진 Fcitx5는 다른 입력기를 쓰지 않을 때 누르면 이 세션에서 켬(로그인 자동 시작은 바꾸지 않음). 엔진·입력기 설치는 하지 않음. 한/영 키가 오른쪽 Alt로 동작하는 키보드는 [키보드 접근성](../companion-shell/KeyboardAccessCard.qml)의 ‘오른쪽 Alt를 한/영 키로 쓰기’(`[keyboard] right_alt_hangul`)로 맞추고, 준비됐다는 안내가 그 스위치를 가리킴. 실제 Fcitx5와 실제 키보드에서는 미확인 | Qt·GTK·브라우저·X11에서 조합·받침 수정·후보창·전환 확인. 실제 Fcitx5에서 확인·추가·되돌리기·켜기 확인. 나중에 설치한 Fcitx5를 로그인 자동 시작에 넣기 |
| 21 | P0 | 터치 전용 화면 키보드 | 부분 · [가상 키보드 프로토콜](../compositor/src/state.rs)과 [입력창 호출](../companion-shell/Windows.qml)은 있음. [앱용 한글 화면 자판](../companion-shell/standalone/TouchKeyboardHost.qml)은 터치 화면이 있는 기기에서 기본으로 켜지고(설정: 자동·항상 켜기·끄기), 터치로 글 입력란을 누르면 저절로 열리고 벗어나면 닫힘. 데몬의 가상 키보드 도우미가 있어야 입력되고 컴포지터의 입력 상태 보고가 있어야 자동으로 동작함. 글자 입력 프로토콜을 쓰지 않는 앱(XWayland 등)에서는 버튼으로 열어야 하며 실기기 확인은 남음 | 키보드 없는 기기에서 검색·암호 입력·잠금 해제 가능. 회전 후 입력란과 확인 버튼이 보임 |
| 22 | P0 | 키보드만으로 사용 | 부분 · [셸 명령](../laptop.py)과 [컴포지터 키맵](../compositor/src/config.rs)이 진입 경로마다 다름 | 마우스 없이 앱 실행·전환·종료, 설정·메뉴·인증 조작. 닫은 뒤 이전 초점 복귀 |
| 23 | P0 | 화면 읽기 | 조건부 · [Orca 연동](../compositor/src/screen_reader.rs)과 [키 처리](../compositor/src/a11y_keyboard.rs) 구현. 음성 출력·잠금 화면 조작 미검증 | 한국어로 앱·선택 항목·오류를 읽고 인증 중 비밀번호는 읽지 않음 |
| 24 | P1 | 배율 확대·고대비·큰 글자 | 부분 · [컴포지터 확대](../compositor/src/zoom.rs)와 [셸 대비](../companion-shell/ThemeCatalog.js)는 별도. 잠금 중 100%, 다중 출력은 포인터가 있는 출력만 확대(키보드 초점은 따라가지 않음) | 확대 초점이 키보드와 출력 이동을 따라가고 큰 글자에서도 대화상자 조작 가능 |
| 25 | P1 | 움직임 줄이기·입력 보조 | 부분 · [셸 설정](../companion-shell/Config.qml)과 컴포지터 애니메이션이 분리. [고정 키·바운스 키](../compositor/src/a11y_keys.rs), [느린 키](../compositor/src/a11y_slow_keys.rs), [마우스 키](../compositor/src/a11y_mouse_keys.rs)(숫자 키패드로 포인터 이동·클릭·끌기)는 [제어 센터 설정](../companion-shell/KeyboardAccessCard.qml)에서 켜고 끄며 기본값으로 되돌림. 걸리거나 잠긴 조합 키, 마우스 키가 눌러 둔 버튼과 왼쪽이 아닌 선택 버튼은 [화면 표시](../companion-shell/standalone/StickyKeysIndicator.qml)로 보여 줌. 느린 키가 키를 받아들였다는 소리·표시와 마우스 키의 속도 설정은 없음. 모두 실기기 미검증 | 한 번의 설정으로 주요 동작 감소. 보조 키 동작을 시험한 뒤 쉽게 취소 가능 |
| 26 | P1 | 마우스·터치패드·제스처 | 부분 · [libinput 설정](../compositor/src/input_config.rs)과 [다중 손가락 동작](../compositor/src/wm/gesture.rs) 구현. [제어 센터 설정](../companion-shell/PointerSettingsCard.qml)에서 탭·스크롤 방향·왼손 버튼·속도·제스처를 바꾸고 기본값으로 되돌림. 연결된 터치패드·마우스를 골라 그 기기에만 탭·스크롤 방향·입력 중 끄기·왼손 버튼·속도를 따로 정하고 지울 수 있음([`[[input_device]]` 항목](../compositor/src/input_mapping.rs), IPC `input-devices`). 포인터를 쓰기 어렵게 만들 수 있는 변경은 10초 안에 유지를 누르지 않으면 원래대로. 제스처는 기기별로 나누지 않음. 이름이 같은 기기 두 대는 한 항목을 같이 씀. 실제 터치패드·마우스에서의 확인(장치별 적용 포함) 미완 | 장치별 속도·왼손·스크롤·탭·제스처 변경과 기본값 복원. 오입력 시 취소 가능 |
| 27 | P1 | 태블릿 전환·자동 회전·펜 | 부분 · [회전 좌표](../compositor/src/input_mapping.rs)와 [펜 필압·기울기](../compositor/src/tablet_input.rs) 구현. 자세 센서 연동 미확인 | 접힘·키보드 분리·회전 잠금에 맞춰 화면과 입력 전환. 그리기 중 손바닥 오입력 방지 |
| 28 | P1 | 단축키 편집·도움말 | 부분 · [단축키 안내](../companion-shell/ShortcutGuide.qml)가 컴포지터의 [현재 바인딩](../compositor/src/binds.rs)(`msg binds`)을 읽어 실제 키로 보여 주고, 키가 없는 동작과 전역 키에 가려지는 패널 키를 행에 표시(실기기 미검증). 컴포지터가 가진 키는 안내의 [편집 화면](../companion-shell/ShortcutEditSheet.qml)에서 바꾸고 기본값으로 되돌림: 함께 누를 키를 고르고 키 하나를 누르며, 다른 동작이 쓰는 키는 확인한 뒤에만 가져옴. [도우미](../companion-shell/standalone/shortcut_settings.py)가 설정 파일 끝의 구역 하나만 고침(실기기 미검증). 명령을 실행하는 기본 키는 바꿀 수 없음. [노트북 기본값](../laptop.py)은 Super+D와 Super+V를 셸에 재배정하지 않음. [관리형 키맵](../companion-shell/standalone/session_profile.py)과 다름 | 실제 활성 키로 안내하고 충돌 시 경고. 한영 전환과 XKB 배열 전환 구분 |

### 창·앱 전환·데이터 교환

| 번호 | 우선 | 사용자 기능 | 상태와 근거 | 완료 기준 |
| --- | --- | --- | --- | --- |
| 29 | P0 | 창 전환·최소화·팝업 초점 | 연결 · [기본 전환기](../compositor/src/shell.rs)와 [셸 전환기](../companion-shell/standalone/NativeSwitcher.qml)가 별개 | 모든 창 최소화, 대화상자, 창 종료 중 전환에서도 선택한 창으로 입력이 돌아옴 |
| 30 | P1 | 창 스냅·분할·그룹 | 연결 · [키와 배치](../compositor/src/config.rs), [그룹 관리](../compositor/src/group_session.rs) 존재 | 터치·드래그·키보드로 반분·사분·삼분할 후 개별 창과 묶음을 원상 복구 |
| 31 | P1 | 작업 공간·전체 보기 | 부분 · [번호 공간 9개](../compositor/src/wm/stack.rs)와 [창 이동](../compositor/src/handlers/window_workspace.rs) 지원. 셸 권한과 프리셋 제약 | 전체 보기에서 창을 옮기고 되돌릴 수 있으며 다른 화면과 작업 공간의 창을 구분 |
| 32 | P1 | 재로그인 후 작업 복원 | 부분 · [스냅 그룹 저장](../compositor/src/group_session.rs)은 선택형이며 앱 식별·재실행 제약 | 동의한 앱과 배치만 복원하고 중복 창·없는 모니터·실행 실패를 안내 |
| 33 | P1 | X11 앱 호환 | 조건부 · [로그인 래퍼](../companion-shell/standalone/marshmallow-session.sh)가 설치된 [xwayland-satellite](../compositor/src/xwayland.rs) 사용 | 설치 누락과 앱 자체 실패 구분. 레거시 앱의 팝업·배율·한글·재실행 확인 |
| 34 | P0 | 복사·붙여넣기·끌어놓기 | 연결 · [선택 데이터](../compositor/src/state.rs)와 [드래그 처리](../compositor/src/handlers/mod.rs) 존재. X11 교차 사용 미검증 | 서로 다른 앱에서 한글·이미지·여러 파일을 양방향 전달하고 취소 시 잔상·입력 고착 없음 |
| 35 | P1 | 클립보드 기록과 지우기 | 조건부 · [텍스트 기록](../companion-shell/standalone/rust/src/clipboard.rs)은 기본 꺼짐. [셸 보관 정책](../companion-shell/SessionExtras.qml) 적용 | 동의 전 수집 금지, 민감 항목 제외, 잠금 중 수집 중단. 고정·삭제·비우기 확인 |

### 셸·검색·일상 도구

| 번호 | 우선 | 사용자 기능 | 상태와 근거 | 완료 기준 |
| --- | --- | --- | --- | --- |
| 36 | P0 | 첫 사용 안내·빠른 설정 | 부분 · [처음 쓰는 법](../companion-shell/Tips.qml)과 [제어 센터](../companion-shell/Controls.qml) 존재. 설치 방식에 따라 안내 키와 실제 동작이 다름 | 새 계정에서 안내만 보고 앱·소리·네트워크·설정 검색·원복까지 완료 |
| 37 | P0 | 앱 실행·통합 검색 | 연결 · [런처](../companion-shell/Launcher.qml)가 앱·설정·창·최근 파일·즐겨찾기 검색 | 한글 초성·영어로 검색하고 실행 중인 창에 복귀. 결과 없음과 검색 실패 구분 |
| 38 | P1 | 파일 검색·미리보기 | 부분 · [파일 검색](../companion-shell/standalone/rust/src/file_search.rs)과 [미리보기](../companion-shell/standalone/rust/src/file_preview.rs)에 범위 제한. [폴더 검색 helper](../companion-shell/standalone/rust/src/favorite_folders.rs)가 홈 안의 선택 폴더만 검색(`folders search-in`)하고 실제 범위·건너뛴 폴더 이유·잘림 이유를 반환하며, 표시한 결과의 유지·변경·이름 바뀜·삭제를 다시 확인(`folders recheck`). 셸 연결은 남음 | 선택한 폴더만 검색. 범위와 결과 잘림을 안내하고 삭제·이동된 파일은 다시 확인 |
| 39 | P1 | 알림 센터·앱별 정책 | 부분 · [알림 서버](../companion-shell/NotifierState.qml)와 [검색·음소거](../companion-shell/NotifyCenter.qml) 지원. 앱별 팝업 끄기는 [설정 파일](../companion-shell/SettingsSchema.js)에 저장해 재시작 후에도 유지하고, 화면 동작 탭에서 확인·해제. 보존 기간 선택과 잠금 중 본문 보호는 없음 | 앱별 허용·차단과 보존 기간을 선택. 재시작 후 정책 유지, 잠금 중 본문 보호 |
| 40 | P1 | 집중·방해 금지 | 연결 · [타이머](../companion-shell/TimerState.qml)와 [긴급 알림 예외](../companion-shell/NotificationPolicy.js) 구현 | 회의·집중 종료 후 수동 변경 보존. 배터리 등 긴급 경고 전달 |
| 41 | P1 | 상태 표시줄·트레이·위젯 | 조건부 · [트레이 모듈](../companion-shell/TrayCollection.qml)과 [위젯 보드](../companion-shell/WidgetBoard.qml) 사용 | 모듈 누락 시 복구 안내. 가로·세로에서 한글이 잘리지 않고 주요 터치 영역 48×48 논리 px 이상 |
| 42 | P1 | 날짜·시간·언어·지역 | 부분 · [날짜와 시간 카드](../companion-shell/SystemTimeCard.qml)는 [데몬](../companion-shell/standalone/rust/src/shell_helpers.rs)의 timedate1 호출로 시간대(한글 검색)·자동 동기화를 변경하고 polkit 대화형 인증을 사용. 동기화 여부·RTC 현지 시간 경고·세션 언어와 시간 형식 표시. [별도 helper](../companion-shell/standalone/rust/src/locale_time.rs)는 동기화됨·대기·수동·불가, 시스템과 세션의 언어·날짜 형식 차이, 재로그인 필요 여부를 구분하고 `--confirm`과 polkit 인증으로 설정 변경. 셸의 수동 시각 설정·언어 및 지역 변경과 실기기 인증 검증은 남음 | 시각 동기화 여부, 표준 시간대, 언어·날짜 형식, 재로그인 필요 여부 구분 |
| 43 | P1 | 테마·바탕화면·설정 복구 | 연결 · [셸 테마](../companion-shell/ThemeCatalog.js), [벽지](../companion-shell/standalone/NativeWallpaper.qml), [설정 스냅샷](../companion-shell/standalone/settings_snapshots.py) 구현 | 출력·잠금 화면 적용 범위 명시. 잘못된 설정이나 쓰기 중단 후 마지막 정상본 복원 |

### 네트워크·주변 기기

| 번호 | 우선 | 사용자 기능 | 상태와 근거 | 완료 기준 |
| --- | --- | --- | --- | --- |
| 44 | P0 | Wi-Fi 연결 | 조건부 · [주변망](../companion-shell/standalone/rust/src/wifi_nearby.rs)과 [접속](../companion-shell/standalone/rust/src/wifi_join.rs)은 NetworkManager 기반 | 새 개인용 망·저장망 연결, 잘못된 암호 재입력, 절전 후 재연결, 인터넷 없음 표시 |
| 45 | P1 | 기업망·숨김망·공공망·핫스팟 | 부분 · [신규 연결](../companion-shell/standalone/rust/src/wifi_join.rs)은 개방망과 개인용 인증 중심. 제어 센터에서 숨김망 이름·보안 방식(암호 없음·개인용·WPA3 전용)을 직접 입력해 연결(`wifi-join-hidden`)하고 [WPA2 핫스팟](../companion-shell/standalone/rust/src/hotspot.rs) 상태 확인·시작·중단 가능(모의 NM 검증). 데몬에는 [장치별 로그인 필요 상태](../companion-shell/standalone/rust/src/wifi_portal.rs)와 [임시 핫스팟](../companion-shell/standalone/rust/src/wifi_hotspot.rs)도 있음 | 802.1X 설정(숨김망 포함), 장치별 공공망 로그인 안내, 숨김망 연결과 핫스팟 시작·중단·상태 표시 실기기 확인 |
| 46 | P1 | 유선·IP·DNS·프록시 | 부분 · 제어 센터 네트워크 정보 아래 [유선 연결 IP·DNS 카드](../companion-shell/WiredSettingsCard.qml)에서 활성 유선 연결의 장치·링크·IPv4·IPv6(읽기 전용)를 보고 IPv4를 자동(DHCP)·수동·자동 주소 + 직접 DNS로 변경. [`wired-settings` helper](../companion-shell/standalone/rust/src/wired_settings.rs)가 NetworkManager D-Bus로 메모리에만 적용, 연결 확인 후 20초 유지/되돌리기 확인, 실패·무응답 시 원복(모의 NM 검증). NetworkManager나 유선 장치가 없으면 숨김. [망 상태 조회](../companion-shell/standalone/rust/src/shell_helpers.rs)와 [nmcli 기반 helper](../companion-shell/standalone/rust/src/wired.rs)도 있음. 프록시는 읽기 전용. 실기기 확인은 남음 | 자동·고정 주소, DNS 변경 후 연결 재검사와 실패 원복 제공 |
| 47 | P1 | VPN | 부분 · 제어 센터에서 [저장된 VPN·WireGuard 프로필 연결·해제](../companion-shell/standalone/rust/src/vpn.rs). [데몬 helper](../companion-shell/standalone/rust/src/vpn_helpers.rs)는 목록·연결·해제와 OpenVPN·WireGuard 가져오기 지원. 가져오기·만들기·편집 화면은 배포판 도구에, 인증은 비밀 에이전트에 위임 | 가져오기·인증·연결·해제, 연결 실패와 실제 경로 상태 표시 |
| 48 | P1 | 블루투스 | 조건부 · [BlueZ 페어링](../companion-shell/standalone/rust/src/bt_pairing.rs)과 기기 관리. 직접 PIN 입력과 다중 어댑터 제약 | 키보드·헤드셋을 등록하고 재연결·삭제. 인증 취소와 시간 초과 후 재시도 가능 |
| 49 | P0 | 소리·마이크·앱별 음량 | 조건부 · [PipeWire 장치 제어](../companion-shell/AudioDeviceState.qml)와 [시험 UI](../companion-shell/AudioDevicePanel.qml) 존재 | 통화 중 헤드셋 전환·마이크 음소거·장치 분리 후 실제 입출력과 표시 일치 |
| 50 | P1 | 미디어 키·재생 제어 | 조건부 · [MPRIS](../companion-shell/MediaState.qml)와 [초기 키 설정](../laptop.py)에 의존 | 플레이어 두 개에서 선택한 앱만 제어. 설치 후 추가한 도구의 키도 재설정 가능 |
| 51 | P1 | 프린터·스캐너 | 부분 · 제어 센터 [프린터 카드](../companion-shell/PrinterCard.qml)는 [CUPS 조회](../companion-shell/standalone/rust/src/printer_control.rs)로 상태·기본 프린터·내 대기 작업을 표시하고 확인 후 내 작업 하나만 취소. 기기 추가는 배포판 도구에 위임. [데몬](../companion-shell/standalone/rust/src/printers.rs)에서 시험 인쇄·스캐너 목록·관리 도구 감지 지원. 셸의 시험 인쇄·스캔 저장과 실기기 CUPS·SANE 검증은 남음([OS-31](MODERN-OS-FOUNDATION.ko.md)) | 배포판의 CUPS·스캐너 서비스로 기기 추가, 시험 인쇄, 취소, 스캔 저장까지 완료 |

### 앱·파일·저장 장치

| 번호 | 우선 | 사용자 기능 | 상태와 근거 | 완료 기준 |
| --- | --- | --- | --- | --- |
| 52 | P0 | 내장 앱 등록·실행 | 연결 · [노트북 설치](../laptop.py)가 [번들 복사](../touch_session.py)와 같은 설치 기록으로 [메뉴 항목](../apps/native/launcher.py)을 등록·갱신·제거. 사용자 편집본은 보존하고 설치 결과에 [등록 상태와 앱별 의존성](../apps/native/menu_report.py)을 안내. `--no-apps`로 끄고 `update --apps`로 다시 켬. 실기기 셸 앱 목록 확인은 남음 | 빈 계정의 앱 목록에서 기본 도구를 실행하고 누락된 [앱별 의존성](../apps/native/app_catalog.py)을 안내. 갱신·제거 시 개인 항목 보존 |
| 53 | P0 | 파일 관리자와 기본 앱 | 부분 · [Super+E](../companion-shell/shell.qml)는 데몬의 `open-folder ~`로 홈 폴더 열기를 요청. [데몬](../companion-shell/standalone/rust/src/default_apps.rs)은 기본 앱으로 열 수 없으면 설치된 파일 관리자, 내장 파일 앱 순으로 선택하며 요청 후 자동 재시도하지 않음. [설정](../companion-shell/Controls.qml)에서 HTTP·HTTPS와 JPEG·PNG를 각각 묶어 지정하거나 [형식별](../companion-shell/standalone/rust/src/desktop_apps.rs)로 따로 지정. [격리된 GIO 검사](../tests/test_default_apps.py)는 연결값과 테스트 앱으로 HTTPS 링크·PNG 파일이 전달되는지 검증. 실제 앱·포털의 열기 동작은 실기 확인이 남음 | 기존 파일 관리자가 없어도 폴더 열기 가능. 웹·메일·PDF·미디어 기본 앱 선택과 실제 열기 일치 |
| 54 | P0 | 파일 복사·이동·삭제·복원 | 연결 · 자체 앱에 [복사](../apps/native/files_copy.py), [이동](../apps/native/files_move.py), [휴지통](../apps/native/files_standard_trash.py), [진행 표시](../apps/native/files_progress.py) 구현. [선택 해제·분할 전송·이동 대신 복사·미시도 파일만 복사](STANDALONE.ko.md#파일-복사와-이동-54번)를 [Qt 오프스크린 입력](../apps/native/tests/test_qml.py)과 [임시 파일 오류 주입](../apps/native/tests/test_files_transfer_recovery.py)으로 검사. [목록·격자](../apps/native/qml/Files.qml)에서 창 크기를 바꿔도 키보드로 선택한 항목이 온전히 보이는지, 휠로 다른 곳을 보고 있을 때는 선택 위치로 튀지 않는지 글자 크기 100%·130%로 오프스크린 검사. [마시멜로 전용·표준 홈 휴지통 이동·복원](../apps/native/tests/test_files_trash_recovery.py) 중 저장 공간·할당량 부족, 읽기 전용, 크기 제한, 장치·권한 등 오류가 나면 원래 위치와 휴지통을 모두 확인하도록 안내. 일괄 이동은 [이동·미시도·중단 항목을 구분](../apps/native/tests/test_files_batch.py). [휴지통 새로고침과 복원](STANDALONE.ko.md#휴지통에서-복원하기-54번): 복원 결과가 불확실하면 해당 항목만 목록에서 숨김. 새로고침 후 기록이 남아 있으면 다시 선택해 복원 가능. 이름이 충돌하면 같은 복구 기록을 다시 확인한 경우에만 바로 재시도 가능. 임시 폴더에서 이동 전후 오류, 기존 파일 보존, 복원한 파일의 내용을 검사. 실제 외장 디스크 분리·복원 확인은 남음 | 이름 충돌·취소·용량 부족·외장 디스크 분리 시 원본 보존. 휴지통에서 원위치 복구 |
| 55 | P1 | 앱 설치·업데이트·제거 | 부분 · [데몬](../companion-shell/standalone/rust/src/flatpak.rs)에서 앱 관리자 감지와 Flatpak 목록·업데이트·권한 조회. 설치·제거와 셸 화면은 후속 | 우선 지원 배포판의 앱 관리자나 Flatpak과 연결. 출처·권한·예상 용량·취소·제거 후 데이터 처리 안내 |
| 56 | P1 | 응답 없는 앱 종료 | 부분 · [작업 관리자](../apps/native/process_host.py)와 [종료 대상 확인](../apps/native/process_stop.py) 구현. 노트북 설치가 다른 내장 앱과 함께 메뉴에 등록. 단축키 배정은 컴포지터·셸 몫으로 남음 | 메뉴·단축키로 열고 CPU·메모리·프로세스 확인. 대상이 바뀌면 중단하고 종료 전 확인 |
| 57 | P1 | USB와 암호화 볼륨 | 부분 · [UDisks2](../companion-shell/standalone/rust/src/storage.rs)로 마운트·열기·해제. 제어 센터에서 잠긴 LUKS 볼륨을 표시하고 [가린 암호 입력](../companion-shell/ExternalStorageUnlock.qml)으로 잠금 해제 후 연결(암호는 데몬 표준 입력으로만 전달, 저장·재시도 없음). 마운트 해제 시 다시 잠그고, 드라이브의 모든 마운트가 해제되면 `전원 끄기`를 제공해 성공한 뒤에만 "이제 뽑아도 됩니다"를 표시. 열린 파일은 강제하지 않고 "사용 중인 파일이 있어 꺼낼 수 없습니다"로 안내. 사설 D-Bus 모의 UDisks2로만 검증했고 실제 USB·LUKS 장치와 polkit은 미검증. 포맷·분할·암호화 볼륨 생성·키링 저장은 범위 밖 | 쓰는 중 분리 경고, 인증 취소, 안전 제거 가능 여부 표시. 재연결 후 복사본 일치 |
| 58 | P1 | 공간 부족·디스크 상태 | 부분 · [사용량 분석](../apps/native/disk_scan.py) 구현. [설정 → 일반 → 저장 장치별 여유 공간](../companion-shell/DiskSpaceCard.qml)에서 ‘확인’을 누르면 [Rust 데몬](../companion-shell/standalone/rust/src/disk_health.rs)의 `disk-space`로 파일 시스템별 용량 조회. 부족한 항목부터 표시하고 읽기 전용·부분 집계 구분. [디스크 상태 → 기록 보기](../companion-shell/DiskHealthCard.qml)로 장치별 SMART 기록의 시각·경고·확인 불가를 구분. 새 측정은 하지 않음. 정리·진단 도구 연결, 파티션 관리 화면과 실기기 SMART 확인은 남음 | 부족한 공간과 부분 집계를 구분. 정리 전 대상·예상 용량 표시, 장치 진단 도구 연결 |
| 59 | P1 | 미리보기·압축·기본 뷰어 | 조건부 · [파일 미리보기](../apps/native/files_preview.py), [압축](../apps/native/archive_host.py), [사진·PDF·미디어](../apps/native/app_catalog.py) 존재. 미리보기 실패는 `code`(`too-large`·`corrupt`·`unsupported`·`encoding`·`not-text`·`no-thumbnail`·`changed`·`permission`·`unreadable`·`cancelled`)와 한국어 메시지로 구분하고, 큰 이미지는 크기만 보고 읽지 않음. [압축 오류 분류](../apps/native/archive_errors.py)는 `unsafe-path`·`encrypted`·`unsupported`·`unsupported-format`·`too-large`·`corrupt`·`no-space`·`exists`·`staging-left` 등을 `archiveErrorCode`·`archiveLeftover`로 알리며, 쓰기 전에 여유 공간을 확인하고 실패하면 대상에 남기지 않거나 지우지 못한 임시 폴더를 알림. 두 오류 모두 [다른 앱 후보](../apps/native/open_with.py)(`openWith`: mimeapps.list 기본 앱 우선, 실행하지 않음)를 함께 줌. 미지원 형식은 Files의 `previewUnavailable`. 셸·화면의 다른 앱 선택 연결은 남음, 실기기 확인 전. [사진 다시 열기와 편집](STANDALONE.ko.md#사진-다시-열기와-편집-59번): 첫 사진을 읽지 못하면 같은 파일을 다시 열고, 폴더의 사진을 한 장도 읽을 수 없으면 폴더를 다시 검색. 사진 한 장만 있을 때는 이동 버튼과 목록을 숨김. [Qt 오프스크린 검사](../apps/native/tests/test_photos_qt.py)로 임시 사진 재시도와 편집 도구의 키보드 포커스 확인. [PDF 읽기와 페이지 편집](STANDALONE.ko.md#pdf-읽기와-페이지-편집-59번): 문서가 없을 때는 열기와 안내만 표시하고, 한 페이지 문서에서는 페이지 이동과 목록을 숨김. 여러 페이지를 읽을 때는 축소판 배열이 바뀌어도 확대해서 읽던 위치를 유지. [Qt 오프스크린 검사](../apps/native/tests/test_pdf_qt.py)로 임시 PDF의 열기 실패 후 정상 열기, 좁은 창에서 편집 도구와 복사본 저장의 키보드 접근 확인. [ZIP 내용 찾기와 압축 해제](STANDALONE.ko.md#zip-내용-찾기와-압축-해제-59번): 좁은 창에서 목록을 검색하는 동안에도 해제 버튼을 유지. `Ctrl+F`로 검색에 진입하고 `Esc`로 검색어만 지움. 저장 공간·권한·장치 문제를 구분하고 쓰기 실패를 자동으로 재시도하지 않음. [Qt 호스트 검사](../apps/native/tests/test_archive_host_qt.py)는 임시 ZIP과 주입한 저장 오류에서 재시도·취소·충돌·공개 후 확인 실패를 구분. 실기기와 다른 뷰어의 오류 처리 확인은 남음 | 한글 경로·큰 파일·손상된 문서·지원하지 않는 형식에서 오류와 다른 앱 선택 제공 |
| 60 | P1 | 개인 파일 자동 백업·복원 | 부분 · [개인 파일 백업 CLI](../companion-shell/standalone/file_backup.py) 구현: 폴더·대상·주기(daily/weekly/수동)·보관 개수 설정, 대상 연결 누락 기록(종료 코드 75·status alert), 임시 이름→rename 스냅샷과 하드링크 절약, 다른 위치 복원 후 추가/삭제/변경 JSON, systemd --user 타이머 유닛 파일 생성([문서](STANDALONE.ko.md#개인-파일-예약-백업과-다른-위치-복원-60번)). [설정 스냅샷](../companion-shell/standalone/settings_snapshots.py)·[메모 백업](../apps/native/notes_backup.py) 유지. [설정 → 일반 → 파일 백업](../companion-shell/FileBackupCard.qml)에서 예약 상태·다음 실행·현재 설정의 마지막 성공과 최근 불완전·실패·누락 확인. 대상·원본 변경 시 이전 기록은 분리하고, 이전 사본은 내용까지 같을 때만 하드링크로 재사용. 직전 색인 누락·손상 시 원본에서 새로 복사하고, 검증 못 한 사본은 보관 개수에서 제외해 자동 삭제하지 않음. 시계가 뒤로 가도 새 백업을 유지. 예약 실행은 결과만 출력. `restore latest-complete --preview`로 최신 성공본과 선택한 파일의 용량 확인. `--check-to`로 복원 위치의 여유 공간을 쓰기 없이 조회. `--to`는 다시 확인해 부족하면 복사 전에 중단(용량 미확인 시 시도). 불완전한 백업도 별도 보관하며 ID로 복원 가능. 설정 변경·복원 화면 및 자동 알림은 남음, 실기기 외장 디스크·타이머 미확인 | 폴더·대상·주기를 선택하고 연결 누락을 알림. 이전 버전을 다른 위치에 복원해 내용 비교 |
| 61 | P2 | 파일 보내기·공유 | 부분 · [파일 앱](../apps/native/qml/Files.qml)에서 지원하는 문서 하나를 ‘다른 앱으로 열기 → 이번만 열기’로 전달. 기본 앱은 유지하고 취소하거나 대상이 바뀌면 열지 않음. [격리 검사](../tests/test_open_with.py)에서 선택한 앱의 경로·URI 수신 확인. [공유 대상 CLI](../apps/native/share_targets.py) 구현: 파일 형식(여러 파일은 모두 받는 앱)에 맞는 설치된 앱과 페어링·신뢰된 OBEX 파일 전송 블루투스 기기를 표시하고 도구 없음·꺼짐은 확인 불가로 구분, `--confirm` 없으면 계획만, 보내기 직전 파일 재확인, 전송 상태·취소([문서](STANDALONE.ko.md#파일-보내기공유-대상-61번)). [공유 메뉴 계획 OS-21](MODERN-OS-FOUNDATION.ko.md)의 셸 공유 메뉴 연결과 포털 공유는 남음, 실제 블루투스 전송 미확인 | 파일 형식에 맞는 앱과 승인된 기기를 표시하고 전송 전 대상 확인·취소 지원 |

### 인증·개인정보·화면 공유

| 번호 | 우선 | 사용자 기능 | 상태와 근거 | 완료 기준 |
| --- | --- | --- | --- | --- |
| 62 | P0 | 관리자 인증 | 조건부 · [Polkit 에이전트](../companion-shell/standalone/PolkitAgentHost.qml) 등록과 모듈 필요 | 요청 주체와 작업 표시. 거절·시간 초과·서비스 부재 시 원래 화면으로 복귀 |
| 63 | P1 | 계정·암호 변경·사용자 전환 | 부분 · [계정 helper](../companion-shell/standalone/rust/src/accounts.rs)(`accounts`, `account-tools`)가 AccountsService와 logind를 읽기 전용으로 조회해 관리자 여부·잠김·마지막 관리자·사용자별 실행 중 세션 수를 표시하고, 암호 변경·사용자 관리는 호스트 도구 목록으로만 넘김. 사용자 전환 경로는 [세션 동작](../companion-shell/standalone/rust/src/session_actions.rs)에 없음. 셸 연결은 남음. [OS-04](MODERN-OS-FOUNDATION.ko.md) 계획 | 호스트 인증·계정 서비스에 위임하고 마지막 관리자와 다른 사용자의 실행 중 세션 보호 |
| 64 | P1 | 자격 증명 보관 | 부분 · [원격 접속](../companion-shell/remote.py)에 secret-tool 연동. [키 저장소 helper](../companion-shell/standalone/rust/src/keyring.rs)(`keyring-status`, `keyring-lock ID --confirm`)가 서비스 없음·잠김·열림을 구분하고 잠근 뒤 다시 읽어 확인. 비밀값은 읽지 않으며 잠금 해제·항목 저장·삭제는 없음. 셸 연결은 남음 | 서비스 없음과 잠김을 구분. 동의한 항목만 저장하고 삭제·잠금 후 재인증 확인 |
| 65 | P0 | 앱 권한·사용 중 표시 | 부분 · [상단 표시](../companion-shell/PrivacyIndicator.qml)는 [오디오 입력](../companion-shell/AudioPrivacyLogic.js)과 [PipeWire 그래프](../companion-shell/standalone/rust/src/media_privacy.rs)로 마이크·카메라·포털 화면 공유와 사용 앱을 표시. PipeWire 밖 카메라·포털 밖 캡처는 [진단](../companion-shell/standalone/rust/src/session_diagnostics.rs)에서 확인 불가. 별도 [데몬 helper](../companion-shell/standalone/rust/src/app_permissions.rs)는 포털 권한 조회·앱별 철회와 카메라 장치를 연 프로세스 관측을 지원하며 `device-usage`만으로는 마이크·화면 공유 확인 불가. 셸에서 중지·권한 철회는 남음 | 마이크·카메라·공유 사용과 확인 불가를 구분. 식별 가능한 앱과 철회 가능한 권한만 정확히 표시 |
| 66 | P0 | 캡처 접근과 잠금 경계 | 부분 · [클라이언트 구분](../compositor/src/state.rs)과 [잠금 처리](../compositor/src/handlers/lock.rs) 구현. 포털과 직접 요청의 정책은 별도 | 잠금·출력 변경 시 대기 중 캡처를 취소하고 보호된 프레임과 이전 화면이 새로 노출되지 않음 |
| 67 | P0 | 브라우저·회의 화면 공유 | 조건부 · [wlr 포털 설정](../companion-shell/standalone/install_compositor.py)과 [screencopy](../compositor/src/handlers/screencopy.rs) 구현. 실제 앱의 창 선택 지원 미확인 | 제공 가능한 대상만 나열. 공유 승인·거부·중지·잠금 후 수신 측 영상과 표시 상태 확인 |
| 68 | P1 | 스크린샷 | 연결 · [컴포지터 캡처](../compositor/src/backend/mod.rs)와 [셸 캡처](../companion-shell/CaptureState.qml)는 경로가 다름. 영역 선택에 외부 도구 필요 | 전체·현재 화면·영역을 구분하고 혼합 배율에서 정확히 저장. 취소 후 빈 파일 없음 |
| 69 | P1 | 화면 녹화·소리 | 부분 · [포털 녹화](../companion-shell/portal_record.py)는 기본 단일 화면·무음. `--audio mic\|system\|both`(wpctl 기본 장치, 확인 불가는 그대로 안내), `--multiple`·`--types monitor,window`, `--plan`(음원·여유 공간 기준 대략 시간)과 선택 후 스트림 해상도 안내, 중지 시 WebM 마무리(Segment 크기) 검증 추가. 셸 연결은 남음(중지 버튼·음원 선택 UI). 실제 PipeWire 녹음·재생 미검증. [자체 녹화](../compositor/src/recording.rs)는 실험 기능 | 가능한 시간·해상도·음원 안내. 항상 보이는 중지 버튼과 정상 재생 가능한 결과 파일 제공 |

### 배포·장애 대응·성능

| 번호 | 우선 | 사용자 기능 | 상태와 근거 | 완료 기준 |
| --- | --- | --- | --- | --- |
| 70 | P0 | 번들 갱신·제거·중단 복구 | 연결 · [설치 트랜잭션](../touch_session.py)과 [노트북 갱신](../laptop.py) 구현 | 컴포지터와 데몬을 함께 교체. 쓰기 실패나 중단 시 복구하고 기존 데스크톱·개인 설정 보존 |
| 71 | P0 | 이전 정상 버전으로 복원 | 부분 · [노트북 갱신](../laptop.py)이 교체 직전 [번들 체크포인트](../touch_rollback.py)를 검증·교체하고 [설정 스냅샷](../companion-shell/standalone/settings_snapshots.py)을 남김. TTY에서 `laptop.py rollback` 미리보기·적용. 임시 홈 검사만, 실기기 미확인. 설정 복원은 세 묶음 한정 | 갱신 전 복원본 검증. 시작 실패 시 새 세션을 열지 않고도 이전 번들과 설정 복구 |
| 72 | P1 | 시스템·보안·펌웨어 업데이트 | 부분 · 제어 센터의 [읽기 전용 상태](UPDATES.ko.md#운영체제와-펌웨어-업데이트-상태)는 [PackageKit 캐시와 fwupd 메타데이터](../companion-shell/standalone/rust/src/system_updates.rs)에서 패키지·보안·펌웨어 업데이트와 펌웨어 재시작 대기를 표시. [데몬 상세 조회](STANDALONE.ko.md#시스템펌웨어-업데이트-상태-조회-읽기-전용)는 서명·전원 조건과 재부팅 사유도 보고. 셸의 출처 검증·전원 조건 표시는 남음. 설치·적용은 배포판 도구에 위임하며 [셸 갱신](UPDATES.ko.md)과 구분([OS-03·36](MODERN-OS-FOUNDATION.ko.md)) | 배포판과 펌웨어 서비스의 업데이트 상태, 출처 검증, 전원 및 재부팅 조건 표시. 지원되는 복구만 제공 |
| 73 | P1 | 문제 진단·로그 내보내기 | 연결 · [공유용 보고서](../companion-shell/standalone/diagnostic_report.py)(`laptop.py report`)가 세션 진단·시작 복구 기록·로그 끝부분을 모으고 [가림 규칙](../companion-shell/standalone/report_redaction.py)을 적용. 실기기 로그의 가림 누락은 미확인 | 사용 불가 이유와 복구 방법 표시. 내보내기 전 사용자 경로·앱 제목·네트워크 이름·비밀값 제외 확인 |
| 74 | P0 | GPU 장애와 검은 화면 복구 | 부분 · [KMS 재시도](../compositor/src/backend/kms_recovery.rs)와 [GPU 선택](../compositor/src/native_session/gpu.rs) 구현. 주 출력의 반복 실패 시 한계 | 지원 GPU별로 첫 화면과 복귀를 검증하고 실패 시 진단 가능한 로그인·안전 모드 진입점 유지 |
| 75 | P0 | 장시간 사용 안정성 | 부분 · [프레임 통계](../compositor/src/frame_stats.rs)와 [프로세스 측정](../tests/perf_probe.py) 존재. 실기기 24시간 결과 미확인 | 유휴·영상·창 전환·절전 반복 중 세션 종료, 긴 멈춤, 메모리·파일 디스크립터의 지속 증가 점검 |
| 76 | P1 | 배터리 사용 시간·발열과 성능 | 부분 · [그래픽 품질](../companion-shell/Config.qml)과 [전원 프로필](../companion-shell/PowerPolicy.js) 선택 가능. [전원·온도 측정](../companion-shell/standalone/rust/src/power_thermal.rs)(`power-sensors`·`power-sample`)이 센서 없음·권한 없음·값 0 구분. 셸 연결과 프레임 시간 비교, 실기기 값 미확인 | 같은 작업에서 프레임 시간·소비전력·온도를 실제 비교. 센서 없음과 값 0 구분 |

## 실기기에서 남길 확인 기록

각 시험은 일반 로그인부터 수행하고 관리형 결과를 별도 열에 적습니다. 배포판·GPU·연결한 출력·배율·입력 장치·선택한 잠금 제공자와 재현 절차를 함께 기록합니다. 인증·절전 시험은 민감한 자료가 없는 테스트 계정에서 진행합니다.

| 시험 | 한 번에 따라 할 흐름 | 실패로 볼 증상 | 일반 | 관리형 |
| --- | --- | --- | --- | --- |
| 새 계정 | 설치 → 로그인 → 무선 연결 → 앱 검색 → 폴더·사진 열기 → 로그아웃 | 앱 누락, 안내 키 불일치, 다른 세션 종료 | 미실시 | 미실시 |
| 잠금·복귀 | 외부 화면 연결 → 수동·유휴 잠금 → 덮개 절전 → 복귀 → 인증 | 인증 전 바탕화면 노출, 기존 앱에 입력 전달, 해제 불가 | 미실시 | 미실시 |
| 장애 | 앱을 열어 둔 채 데몬과 셸을 각각 종료 → 복원 → 안전 모드 확인 | 앱 유실, 무한 재시작, 터치만으로 탈출 불가 | 미실시 | 미실시 |
| 도킹 | 서로 다른 배율 → 변경 미확인 → 다시 적용·확정 → 분리 → 재연결 → 재로그인 | 화면 밖 창, 검은 화면, 입력 좌표 불일치 | 미실시 | 미실시 |
| 한글·접근성 | 키보드 분리 → 한글 조합 중 회전 → 잠금 해제 → 키보드와 Orca로 창 전환 | 조합 유실, 자판이 입력란을 가림, 포커스 분실, 비밀값 낭독 | 미실시 | 미실시 |
| 회의 | 헤드셋 연결 → 입출력 전환 → 브라우저 공유 → 잠금 → 중지 | 잘못된 장치·화면, 승인하지 않은 공유, 중지 후 영상 전달 | 미실시 | 미실시 |
| 파일·호환 | Wayland와 X11 앱 간 복사·드래그 → USB에 저장 → 제거·재연결 → 내용 비교 | 한글 파일명 손상, 원본 유실, 취소 후 잔상 | 미실시 | 미실시 |
| 복구·장기 사용 | 시험 번들 갱신 중단 → 복구 → 개인 파일 복원 → 24시간 사용 | 실행 파일 버전 불일치, 원본 덮어쓰기, 세션 종료·반복 멈춤 | 미실시 | 미실시 |

[컴포지터 CI](../.github/workflows/compositor.yml)는 소프트웨어 렌더링과 중첩 실행, 가상 머신의 VT 전환·잠금·핫플러그 검사를 구분합니다. [물리 GBM 다중 출력 시험](../compositor/tests/multi_output.rs)의 `multi_native_gbm_outputs_present_independently_and_lock`은 전용 장치가 필요해 기본 실행에서 제외됩니다. [노트북 smoke](LAPTOP.ko.md)의 가상 출력 결과만으로 위 표를 통과 처리하지 않습니다.

## 조사 시 실행한 검사

- [자체 로그인 프로필](../tests/test_session_profile_marshmallow.py)과 [입력기 실행 환경](../tests/test_session_entry_ime.py) 검사 29개를 확인했습니다. WSL에서 28개가 통과했고 Node가 없어 건너뛴 야간 모드 선택 검사는 Windows에서 통과했습니다. 실행 인자와 도구 선택에 대한 검사입니다.
- [노트북 설치 검사](../tests/test_laptop_install.py)는 편집 중인 공유 폴더에서 16개 중 2개가 복사본 대조에 실패했습니다. 필요한 파일을 모두 포함한 고정 사본에서는 16개가 통과했습니다. 첫 불일치의 원인 파일은 특정하지 못했습니다.
- Windows에서 명령 전달·잠금 요청·전원·마이크 표시·단축키·전환기·설정 등 JavaScript 검사 11개 파일의 225개 테스트가 통과했습니다. 이번 조사에서는 실제 Quickshell 세션, 가상 머신의 KMS 시험, 물리 GPU·입력 장치 시험을 실행하지 않았습니다.

## 선정 근거

- [GNOME 데스크톱 도움말](https://help.gnome.org/gnome-help/)과 [접근성 안내](https://help.gnome.org/gnome-help/a11y.html)를 기준으로 파일·기기·사용자 설정과 보조 기술의 범위를 잡았습니다. [다중 화면 적용 절차](https://help.gnome.org/gnome-help/display-dual-monitors.html)에서 변경을 확인하지 못했을 때의 복구를 참고했습니다.
- [Windows 멀티태스킹](https://support.microsoft.com/en-us/windows/experience/how-to-multitask-in-windows)과 [파일 기록](https://support.microsoft.com/en-us/windows/experience/backup-recovery/backup-and-restore-with-file-history)을 참고해 창 배치, 앱 복원, 개인 파일의 이전 버전 복구를 각각 판정했습니다.
- [macOS 제어 센터](https://support.apple.com/ko-kr/guide/mac-help/mchl50f94f8f/27/mac/27)의 사용 중 표시와 [XDG ScreenCast](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html)의 공유 흐름을 참고했습니다. [포털 선택 설정](https://flatpak.github.io/xdg-desktop-portal/docs/portals.conf.html)과 실제 스트림 수신을 따로 확인합니다.
- [Wayland 세션 잠금 규격](https://wayland.app/protocols/ext-session-lock-v1)은 전체 출력의 잠금 확인과 잠금 클라이언트 종료 시 보호 유지를 요구합니다. [systemd 절전 억제 규칙](https://systemd.io/INHIBITOR_LOCKS/)에 따라 지연 시간이 끝나는 경우도 시험합니다.
- [Fcitx의 Wayland 안내](https://fcitx-im.org/wiki/Using_Fcitx_5_on_Wayland)와 [Flatpak 사용 안내](https://docs.flatpak.org/en/latest/using-flatpak.html)를 참고해 입력기·패키지 서비스와 셸의 책임을 나눴습니다.

AI 조작·휴대전화 연속 작업·게임 모드·테마 마켓은 [기존 확장 계획](MODERN-OS-FOUNDATION.ko.md)에 남깁니다. 이 목록에서는 기본 세션을 매일 쓸 수 있는지에 우선순위를 뒀습니다.
