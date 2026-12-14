# Marshmallow · 마시멜로

우유빛 종이, 코코아색 글자, 말랑한 버튼으로 만드는 **디저트 데스크톱**입니다. Quickshell QML 터치 셸과 Rust 데몬(`companion-shell/standalone/`)을 현재 개발·검증 기준으로 삼아 앱 바·제어 센터·바탕 화면 위젯·다이나믹 아일랜드·창 배치·네이티브 앱(`apps/native/`)을 제공합니다. 가로에서는 두 창이나 사분면을 나란히 배치하고, 세로에서는 위아래로 펼쳐 쓸 수 있습니다.

**장기적으로는 전용 Wayland 컴포지터 [`compositor/`](compositor) (`marshmallow-compositor`, Smithay 0.7 · GPL-3.0-or-later)까지 자체 개발해 주력 컴포지터로 전환할 예정입니다.** 현재 0단계(중첩 `winit` · `headless`, 4방향/사용자 정의 스냅·스냅 그룹·Overview·연속 스트립·번호 작업 공간 9개)에 더해, Stage 1~6 프로토타입(`wlr-screencopy-unstable-v1` 화면 캡처, `xwayland-satellite` 연동, `wlr-foreign-toplevel-management` 창 제어 및 `MARSHMALLOW_COMPOSITOR=marshmallow` 데몬 백엔드, 터치패드 제스처·`tablet-v2`, DRM 커넥터 자동 선택·`--allow-active-takeover`·출력 회전·libinput 설정, 로그인 세션 프로토타입)까지 구현돼 있으며, 과도기 기준으로는 기존 컴포지터(Hyprland·Niri·Wayfire·Labwc·KWin) 위 독립 세션을 함께 유지합니다. KDE Plasma 6 전역 테마·패널·알림 호환 경로는 아직 동작하지만 곧 제거할 예정입니다.

| 문서 | 다루는 내용 |
| --- | --- |
| **[전체 문서 목차](docs/README.ko.md)** | 설계 규격(HIG), 독립 세션·전용 컴포지터, 앱·호환성·AI, 기술 연구·아카이브 전체 색인 |
| [독립 세션 안내](docs/STANDALONE.ko.md) · [세션 프로필](docs/SESSION-PROFILES.ko.md) | 현재 개발 기준인 Rust 데몬 + Quickshell 독립 Wayland 세션과 실험 로그인 프로필 |
| [전용 컴포지터](docs/COMPOSITOR.ko.md) · [컴포지터 세부 문서](docs/compositor/README.ko.md) | 자체 개발 중인 `marshmallow-compositor`(0단계~6단계), 보조 기술·입력 브리지와 외부 컴포지터 비교 |
| [제품 방향](docs/PRODUCT-DIRECTION.ko.md) · [개발 로드맵](docs/ROADMAP.ko.md) · [기술 전략](docs/OS-TECHNOLOGY-STRATEGY.ko.md) | 제품 원칙, v0.1~v1.0 및 OS-01~60 백로그, 전용 컴포지터·앱·AI 확장 방향 |
| [검증 기록](VERIFICATION.md) · [독립 데스크톱 필수 기능](docs/NATIVE-SESSION-ESSENTIALS.ko.md) · [현대 OS 확장](docs/MODERN-OS-FOUNDATION.ko.md) | 41개 CI 워크플로우, QML 121개 스위트 등 검증 자산 현황 및 필수 기능 점검표 ([초기 인수인계 기록](docs/archive/HANDOFF-2026-12-06.ko.md)) |

![딸기우유 테마의 기존 Plasma 기준판 바탕 화면과 Dolphin 창](art/Workspace.png)

위 이미지는 기존 기준판의 가상 Plasma 세션 캡처입니다. 아래의 새 안내 화면은 실제 QML 부품에 예시 기기 상태를 연결해 렌더했습니다.

[세로 화면](art/Native-Portrait.png) · [앱 서랍](art/Touch-Apps.png) · [스타일 가이드](docs/DESIGN.ko.md) · [눌러보는 견본](docs/스타일-가이드.html) · [검증 환경](VERIFICATION.md) · [과거 통합 기록](docs/archive/INTEGRATION-REVIEW.ko.md)

## 시작하기

### 1. 현재 기준: 독립 Wayland 세션 + Rust 데몬

기존 컴포지터(Hyprland · Niri · Wayfire · Labwc · KWin) 또는 중첩 `marshmallow-compositor`(`ext-toplevel`) 위에서 Rust 데몬(`marshmallow-daemon`)을 빌드해 독립 셸을 실행할 수 있습니다. ([설치·실행 상세](docs/TOUCH-SESSION.ko.md#독립-셸-설치-실험) · [독립 세션 안내](docs/STANDALONE.ko.md))

```sh
cargo build --locked --release --manifest-path companion-shell/standalone/rust/Cargo.toml --target-dir build/standalone-rust
sh companion-shell/standalone/start.sh --probe
sh companion-shell/standalone/start.sh --run
```

독립 셸에서 **오른쪽 위 시계**를 누르면 빠른 조작이 열립니다. 상세 설정은 제어 센터에서 **모든 설정**을 누르거나 앱 보관함에서 `설정`을 검색해 엽니다. 원하는 항목을 알고 있다면 앱 보관함에 `설정: 배율`처럼 입력하세요.

사용자 데이터 폴더(`~/.local/share/marshmallow-standalone/0.1.0/`)에 독립 번들을 설치·갱신하거나, 작업 관리자 런처(`--task-manager`)와 그래픽 복구 창(`--recovery-ui`)·안전 점검(`--safe-mode`)을 사용할 수 있습니다.

```sh
python3 touch_session.py install --standalone --apply
sh companion-shell/standalone/start.sh --recovery-ui
```

### 2. 전용 Wayland 컴포지터 `compositor/` (0단계 + Stage 1~6 프로토타입)

노트북에서는 [독립 세션 설치와 복구 안내](docs/LAPTOP.ko.md)를 참고하세요.
`laptop.py`는 기존 로그인 세션을 유지하면서 컴포지터·데몬·셸을 함께 설치합니다.

저장소 루트의 [`compositor/`](compositor)는 차기 주력 컴포지터를 목표로 개발 중인 Smithay 0.7 기반 Wayland 컴포지터입니다. 중첩 `winit` · `headless` 백엔드와 함께 `ext-workspace-v1` · `marshmallow-window-workspace-v1` · `zwlr_foreign_toplevel_manager_v1` · `zwlr_screencopy_manager_v1` · `xwayland-satellite` 감독 · 출력 회전(`--transform`) · libinput 설정 · 실험적 `native-session`(libseat/DRM/GBM/커넥터 자동 탐색·`--allow-active-takeover`) 및 로그인 세션 래퍼([`marshmallow-session.sh`](companion-shell/standalone/marshmallow-session.sh), [`marshmallow.desktop`](companion-shell/standalone/marshmallow.desktop)) 프로토타입을 포함합니다. ([빌드·규격·6단계 로드맵](docs/COMPOSITOR.ko.md))

```sh
cargo build --locked --manifest-path compositor/Cargo.toml
MARSHMALLOW_COMPOSITOR_BIN=./compositor/target/debug/marshmallow-compositor \
    sh companion-shell/standalone/marshmallow-session.sh --nested
```

### 3. 기존 KDE Plasma 6 시작 도구 및 호환 경로 (제거 예정)

KDE Plasma 6 호환 테마·패널을 시험하려면 압축을 푼 폴더의 **`start-here.desktop` — 마시멜로 시작하기**를 열어 **환경 확인 → 테마 추가 → 모양 선택**을 진행할 수 있습니다.

1. **환경 확인** — 이 컴퓨터에서 Plasma 6 호환 경로를 사용할 수 있는지 확인합니다.
2. **테마 추가** — 추가할 파일을 먼저 읽고, 버튼을 눌러 현재 계정에 설치합니다.
3. **모양 선택** — 테마 선택 화면을 열어 딸기우유·크림·라벤더·민트와 각 밤 테마를 고릅니다.

Linux·KDE Plasma 6·Python 3가 필요하고, 그래픽 시작 화면에는 **PySide6**도 필요합니다. 파일 관리자의 실행 허용과 의존성 준비는 배포판마다 다릅니다. 첫 화면이 열리지 않거나 원래 화면으로 돌아가고 싶다면 **[처음 시작하는 분께](docs/GETTING-STARTED.ko.md)**를 따라 주세요.

터치 셸, 로그인 때 자동 시작, 글꼴·앱별 스타일은 **도움말과 선택 기능 보기**에서 고릅니다. 자동 시작은 처음에 꺼져 있습니다. 터치 셸을 실행한 뒤에는 **오른쪽 위 시계 → 처음 쓰는 법**에서 앱 열기·모양 바꾸기·소리와 인터넷·열린 창으로 바로 갈 수 있습니다.

| 처음 쓰는 법 | 이름이 보이는 기기 설정 |
| --- | --- |
| ![앱·모양·소리와 인터넷·열린 창으로 이어지는 안내](art/Beginner-Guide.png) | ![처음 안내와 화면·인터넷·소리·블루투스 버튼이 있는 제어 센터](art/Beginner-Control-Center.png) |

두 이미지는 Qt 6.12.1의 실제 QML 렌더링이며 기기 상태는 예시입니다. 물리 기기에서 촬영한 화면은 아닙니다.

<details>
<summary>명령어로 설치하거나 기존 Plasma 패널을 쓰려면</summary>

Linux와 Python 3, KDE Plasma 6가 필요합니다. 압축을 풀고 이 파일이 있는 폴더에서 실행합니다. 첫 줄에서 설치 대상을 읽어본 뒤, 다음 줄로 현재 사용자 계정에 테마 파일을 추가할 수 있습니다.

```sh
python3 manage.py install
python3 manage.py install --apply
```

**시스템 설정 → 색상 및 테마 → 전역 테마**에서 **마시멜로 · 딸기우유**를 선택합니다. 크림·라벤더·민트와 각 색상의 밤 테마도 같은 위치에 있습니다. 어두운 창 장식과 색상 스킴을 함께 쓰려면 밤 전역 테마를 고르세요. [다크 모드](docs/legacy-plasma/DARK.ko.md) 이전 벽지가 고정된 화면은 바탕화면 설정에서 해당 색상의 마시멜로 배경을 선택하세요. 아이콘은 **Marshmallow Paper**, 창 장식은 **Marshmallow Touch**입니다.

독은 두 방식 중 하나를 고를 수 있습니다.

- **Plasma 기본 패널을 쓰려면** 편집 모드의 **패널 추가 → 마시멜로 · 두 개의 섬**을 선택하세요. 오른쪽 위에는 시계와 트레이, 아래 가운데에는 앱 실행과 창 전환을 위한 독이 생깁니다. 이전 패널이 같은 자리에 있으면 편집 모드에서 원하는 위치로 옮길 수 있습니다.
- **터치용 앱 서랍과 제어 센터를 쓰려면** 아래 셸을 실행하세요. 압축을 푼 폴더를 계속 사용합니다. 폴더 속 앱과 글꼴을 직접 읽기 때문에 다른 곳으로 옮길 때는 셸을 종료한 뒤 다시 실행합니다.

```sh
sh companion-shell/start.sh --check
sh companion-shell/start.sh --run
```

터치 셸에는 Plasma **Wayland**, **Quickshell**(`qs`), Python 3.9 이상, systemd의 `busctl`이 필요합니다. 열린 터미널에서 **Ctrl+C**로 끝낼 수 있습니다. 기본 설치와 터치 셸 실행은 별개이며, 설치 도구가 데스크톱을 다시 시작하거나 자동 시작 항목을 만들지 않습니다. [셸 실행·설정](companion-shell/README.ko.md)

실행이 안 되거나 기기 설정이 보이지 않으면 `sh companion-shell/start.sh --doctor`로
필수 명령·Wayland/KDE 연결·배포 파일과 선택 기능을 한 번에 점검하세요. `qs`나 `busctl`이
없어도 Python 3만 있으면 원인과 다음 조치를 확인할 수 있습니다. [환경 점검 안내](companion-shell/README.ko.md#환경-점검)

### 터치 셸을 계속 사용하려면

사용자 폴더에 터치 셸을 설치하고 KDE 로그인 때 시작하려면 아래 명령을 실행합니다. `--desktop-font`는 나눔스퀘어라운드를 시스템 글꼴 목록에, `--gtk3`는 네 가지 GTK 3 스타일을 테마 목록에 추가합니다. 필요한 옵션만 선택할 수 있습니다.

```sh
python3 touch_session.py install --autostart --desktop-font --gtk3 --apply
```

이미 설치한 같은 베타의 새 배포본에서는 `python3 touch_session.py status`로 상태를 보고,
`python3 touch_session.py update --details`로 추가·수정·제거·권한 변경 경로를 확인한 뒤 `--apply`를 붙여 갱신합니다.
기존 자동 시작·글꼴·GTK 선택과 개인 설정을 유지합니다. [업데이트 안내](docs/UPDATES.ko.md)

</details>

### 설정 검색

제어 센터의 **설정 검색**을 누르거나 앱 검색창에 `설정: 밝기`, `settings: font`, `설정: ㄱㄲ`처럼 입력하세요. 해당 설정이 있는 화면으로 이동하며 검색만으로 설정을 바꾸지 않습니다. `창:`, `최근 파일:`, `즐겨찾기:`, `파일:`, `폴더:` 접두사로 열린 창·최근 파일·즐겨찾는 폴더·사용자 폴더도 바로 찾을 수 있습니다. 지원하지 않는 캡처 기능은 결과에서 제외합니다.

### 계산·도구와 캡처를 빠르게

제어 센터의 **빠른 도구** 패널(총 **14종 탭**: 일상 계산 도구 8종 + 데스크톱 창·탐색 도구 6종)에서 단위 변환(**결과로 역변환** 포함), 비율을 유지한 이미지 크기·영역 맞춤·백분율, 색상 코드·대비, 날짜·평일 계산, 글자 수(선택 구간·되돌리기), **세계 시계 17도시**(지정 날짜·시각 변환 포함), 더치페이 정산, 무작위 뽑기를 계산해 복사하고, 창 배치·작업 환경 프로필·작업 공간 Overview·창 검색·통합 탐색·통합 검색으로도 바로 이동할 수 있습니다. 평일 계산은 토·일을 제외하며 공휴일은 포함합니다. 색상은 HEX·RGB·HSL 입력과 글자 불투명도를 지원하며 RGBA·합성색 복사도 제공합니다. 앱 검색창에서 `단위`, `비율`, `색상 코드`, `날짜`, `평일`, `세계 시계`, `정산`, `뽑기`로도 엽니다. 계산은 기기 안에서 처리합니다.

**화면 캡처**에는 전체 화면·현재 화면·영역·(KWin) 활성 창, 즉시·3초·5초 또는 0~60초 직접 입력 지연, 마우스 포인터 포함, 취소와 기록 개별 제외를 지원합니다. 독립 세션에서는 `grim`·`slurp` 또는 `MARSHMALLOW_CAPTURE_BACKEND=portal`(XDG Screenshot Portal)을 사용합니다. 최근 결과의 이미지·폴더를 열거나 경로를 복사할 수 있습니다.
[기능별 사용법·미리보기·검증 범위](docs/EVERYDAY-TOOLS.ko.md)

## 태블릿과 데스크톱에서

독과 패널은 손가락을 따라 움직이고, 손을 놓을 때 제스처를 완료합니다. 짧게 끌었다 놓으면 돌아오며, 세로 스크롤과 가로 스와이프를 구분합니다. **[태블릿 제스처 안내](docs/TABLET-GESTURES.ko.md)**에서 전체 조작과 취소 방법을 볼 수 있습니다.

| 하고 싶은 일 | 조작 |
| --- | --- |
| 앱·파일 열기 | 아래 중앙 손잡이를 누르거나 위로 밀면 독이 올라옵니다. 독을 위로 밀거나 맨 왼쪽 버튼을 눌러 앱 보관함을 엽니다. `최근 파일:`(이미지·텍스트 빠른 미리보기·초성 검색)·`즐겨찾기:`·`창:` 검색, 사칙연산(`12*(3+4.5)`), 타이머 명령(`타이머 10`)도 지원합니다. 앱을 길게 누르거나 **⋯**를 누르면 열기·독 고정(최대 8개) 메뉴가 나타납니다. |
| 창 배치·작업 공간 | 열린 창에서 **두 창 나란히** 또는 좌우·사분면 배치와 배치 프리셋을 사용할 수 있습니다. 전용 컴포지터(`compositor/`)에서는 9개 번호 작업 공간(`ext-workspace-v1`)과 `Super+좌/우`·모서리 4분할·드래그 스냅 미리보기를 제공합니다. [독립 세션 창 제어](docs/STANDALONE.ko.md) · [두 창 배치](companion-shell/pairing/INTEGRATION.md) |
| 기기와 모양 조절 | 오른쪽 위 시계를 눌러 제어 센터를 엽니다. 주변 Wi-Fi 스캔·연결 및 암호 입력, 새 블루투스 기기 페어링, 앱별 오디오 스트림 믹서, 외부 저장 장치 마운트/폴더 열기, 클립보드 기록, 야간 모드, Hyprland 화면 돋보기를 지원합니다. **모양과 움직임**에서 색상, 모서리, 서체, 움직임 줄이기, 접근성, 표면 재질을 바꿉니다. |
| 창 사이 이동 | 왼쪽 위 앱 이름을 아래로 밀거나 독의 **열린 창**을 누릅니다. 독립 세션에서는 Alt+Tab 전환기와 작업 공간 띠·창 이동을 사용할 수 있고, Plasma에서는 KWin 한눈에 보기를 엽니다. |
| 패널·알림·복구 조작 | 패널 손잡이를 바깥 방향으로 밀어 닫고, 하위 화면의 제목을 오른쪽으로 밀어 돌아갑니다. 셸 자체 알림 팝업은 옆으로 밀어 보관하고, 알림 센터에서 **새 알림만**·검색·개별 읽음 처리·앱별 팝업 끄기를 제공합니다. `standalone/start.sh`는 반복 시작 실패 차단과 `--recovery-ui` 그래픽 복구 창을 제공합니다. |
| 단축키와 시작 | 제어 센터 → 기기 정보와 문제 해결에서 **키보드 단축키 검색**·**단축키 안내**(9개 그룹 44개, ↑/↓로 항목·그룹 이동, Home/End로 첫·마지막 결과, 첫 항목에서 ↑로 검색창 복귀)와 저장 공간·자동 시작 앱을 열 수 있습니다. |

기본 서체는 끝이 살짝 둥근 **나눔스퀘어라운드**입니다. 터치 셸 안에서 SUIT와 시스템 서체도 고를 수 있습니다. 독과 창의 크기는 논리 픽셀 기준이라 화면 배율을 따릅니다. [한글 작은 글씨 비교](typography/rounded/README.ko.md) · [서체 세 가지 비교](typography/README.ko.md)

## 테마 공방: 색과 촉감 섞기

**오른쪽 위 시계 → 모양과 움직임 → 모양**에서 **테마 고르기 / 직접 조합**을 엽니다. 푸딩·유리·젤리부터 꿀토스트·복숭아셔벗·바닐라뜨개·체리스티커·달빛진주까지 **28종의 테마**를 제공합니다. 5개 테마 묶음으로 골라 보고, 좋아하는 테마는 하트로 모아 보세요.

**14가지 재질과 10가지 토핑 선택**, 기존 네 팔레트와 직접 입력한 강조색·바탕색을 자유롭게 조합합니다. **프리즘·오로라·설탕가루·비눗방울·바느질·금박** 효과를 두 겹까지 더하고, 패널·독·위젯·버튼마다 다른 재질을 고를 수 있습니다. 랜덤 뽑기·색상 유지 뽑기·되돌리기와 말랑·둥실·갸웃 버튼 반응도 제공합니다. 둥근 정도·광택·질감·그림자·효과 농도까지 내 프리셋과 JSON에 보관하며, 테마를 골라도 움직임·접근성·위젯·아일랜드 설정은 유지합니다.

| 테마 공방 직접 조합 (`Theme-Mixer.png`) | 빠른 도구 색상·대비 (`Everyday-Color.png`) |
| --- | --- |
| ![테마 공방 직접 조합 최신 Qt 6.12.1 offscreen 렌더](art/Theme-Mixer.png) | ![빠른 도구 색상·대비 최신 Qt 6.12.1 offscreen 렌더](art/Everyday-Color.png) |

[테마 28종과 자세한 사용법](docs/THEMES.ko.md) · [밝은 테마](art/Material-Themes-Light.png) · [밤 테마](art/Material-Themes-Dark.png) · [효과와 부분별 조합](art/Theme-Effects-Light.png) · [직접 조합 화면](art/Theme-Mixer.png)

위 테마 이미지는 Qt 6.12.1 offscreen·software로 렌더한 실제 QML 부품과 예시 내용입니다. 새 질감과 사용자 색상은 터치 셸에 적용하며, 지원 앱은 기존 네 바탕 팔레트를 사용합니다.

## 위젯과 다이나믹 아일랜드

**제어 센터 → 모양과 움직임**에서 **모양 · 위젯 · 아일랜드 · 프리셋**을 고릅니다.

- **커스터마이징**: 직접 고른 강조색과 밝고 어두운 미리보기, 글자 대비 보정, 카드 모서리, 빠른 프리셋 6종과 내 프리셋 8개를 제공합니다. 야간 전환 시간과 JSON 가져오기·내보내기, 로컬 복구 백업, 이전 모양 복원도 지원합니다.
- **위젯**: 시계 · 타이머와 집중 · 메모 · 음악 · 월간 달력 · 할 일 · 날씨 · 시스템 모니터 · 단축키 · 디데이 · 습관 등 **11종** 중 필요한 카드를 고르고 순서, 네 모서리 위치, 두 크기를 바꿉니다. 달력의 시작 요일, 12/24시간 표시, 집중·휴식 시간과 타이머 **−1분 단축**을 설정합니다.
- **다이나믹 아일랜드**: 여러 플레이어 전환·고정, 앨범 표지, 재생 위치 탐색, 앞뒤 이동, 플레이어 열기를 지원합니다. 일시 정지한 음악도 계속 조작하며 타이머의 일시 정지·재개·시간 추가·**−1분 단축**, 펼침 고정, 자동 접기, 표시할 활동과 너비를 조절할 수 있습니다.

위젯·제어 센터·아일랜드는 같은 타이머를 공유합니다. 작은 화면에서는 스크롤과 키보드로 모든 조작에 접근할 수 있습니다. [자세한 사용법과 검증 범위](docs/PERSONALIZATION.ko.md)

## 네이티브 앱 · 호환 계층 · Mallow AI

셸 외곽을 넘어 전용 앱과 호환성·AI 기반도 같은 저장소에서 함께 개발하고 있습니다.

- **네이티브 앱과 MallowKit ([`apps/native/`](apps/native/README.ko.md))**: 공통 QML UI 키트(`MallowKit` 공개 컨트롤 13종·내부 모듈 포함 총 17개 `qmldir` 항목)와 **기본 메뉴 앱 16종**(파일·메모·캘린더·할 일·계산기·동영상·음악·작업 관리자 `processes`·레퍼런스·압축 관리자·리더·사진·PDF·글꼴·디스크 분석기·클립보드) 및 내장 유틸리티 2종(앱 센터 `compat`, 컨트롤 `gallery` — 총 **18종 카탈로그**)을 제공합니다. [기획 문서](docs/NATIVE-APPS.ko.md)

멜로우킷 화면을 만들려면 [공식 UI 가이드](docs/MALLOWKIT-GUIDELINES.ko.md)와 [실행용 QML 템플릿](examples/mallowkit/README.ko.md)을 참고하세요. [앱 배치 참고 사례](docs/MALLOWKIT-LAYOUT-REFERENCES.ko.md)에는 사용자가 배치를 바꾸고 복원하는 방식도 정리했습니다.

| MallowKit 컨트롤 갤러리 (`Native-Apps-Gallery.png`) | 네이티브 메모 앱 (`Native-Notes.png`) |
| --- | --- |
| ![MallowKit 공통 컨트롤 갤러리 Qt 6.12.1 offscreen 렌더](art/Native-Apps-Gallery.png) | ![네이티브 메모 앱 Qt 6.12.1 offscreen 렌더](art/Native-Notes.png) |

위 네이티브 앱 화면은 Qt 6.12.1 offscreen·software로 렌더한 실제 QML 앱 화면(샘플 데이터)입니다. 물리 기기 촬영 화면이 아닙니다.
- **Mallow Compat ([`apps/compat/`](apps/compat))**: Wine·Waydroid(Android)·Flatpak·Snap·Steam·AppImage와 Java·.NET·Mono·Python·Node.js·DOSBox·ScummVM·Box64·FEX·QEMU user-mode·Bottles·Distrobox 런타임을 명시적으로 계획·실행하고 파일별 호환 경로 후보를 조회하는 앱 호환성 CLI/플래너 계층(실제 앱 호환성은 별도 검증 필요). [호환 계층 문서](docs/MALLOW-COMPAT.ko.md) · [세부 계약](docs/compat/README.ko.md)
- **Mallow AI / Agent Desktop ([`mallow_agent/`](mallow_agent))**: 승인 기반 프로토콜·OpenAI opt-in 어댑터·QML 미리보기 패널·CU0 의미 기반 컴퓨터 사용 fixture. [AI 문서 목차](docs/ai/README.ko.md) · [공급자 연결](docs/AI-PROVIDERS.ko.md)

## 그래픽 품질

**모양과 움직임 → 모양 → 그래픽 품질**에서 간소화(장식·그림자 래스터 숨김), 균형(기존 품질), 정밀(크기 변경 중 더 자주 갱신)을 고를 수 있습니다. 색·배치·기존 모션 설정은 유지합니다. **배터리 사용 시 간소화**를 선택하면 정상 배터리 상태가 확인된 동안만 간소화하고 전원을 연결하면 선택한 품질로 돌아옵니다. 실제 GPU/배터리 효과는 기기별 측정이 필요합니다. [장시간 측정 방법](docs/PERFORMANCE.ko.md)

## 디저트 모션 스튜디오

**제어 센터 → 모양과 움직임 → 디저트 모션 스튜디오**에서 움직임을 조합합니다. 마시멜로 기본 리듬과 Apple·Material·One UI·Fluent에서 영감을 받은 리듬에 **마시멜로·푸딩·젤리·캐러멜·마카롱·소르베·수플레·모찌**의 질감을 더할 수 있습니다. 40개 조합에 속도, 탄성, 감쇠, 늘어남, 눌림, 이동 거리와 영역별 시간을 조절하고 나만의 레시피 4개를 저장합니다.

패널·버튼·독 견본에서 바로 비교하고 같은 설정을 셸 전반에 적용합니다. 움직임 줄이기와 애니메이션 끄기는 선택한 레시피보다 우선합니다. [조합·조절·구현 안내](docs/MOTION-RECIPES.ko.md)

넓은 태블릿에서는 미리보기를 옆에 고정해 두고 조절합니다. 좁은 화면에서는 미리보기와 조절 화면을 오가며 스크롤 위치를 유지합니다. 하단의 되돌리기·다시 적용으로 이번 실행 중의 모션 변경을 최대 20단계까지 복원할 수 있습니다.

![네 가지 리듬과 디저트를 실제 QML 견본에서 비교](art/Motion-Recipes.gif)

[스튜디오 화면](art/Motion-Studio.png) · [8가지 디저트](art/Motion-Desserts.png) · [세부 조절](art/Motion-Tuning.png) · [320px 화면](art/Motion-Studio-Compact.png)

격리된 설정으로 실행한 실제 QML 미리보기입니다. GIF는 비교를 위해 반복되며, 셸의 미리보기는 직접 재생할 때만 움직입니다.

## 앱 아이콘과 앱별 테마 실험실

**제어 센터 → 앱 꾸미기 실험실**에서 설치한 앱을 골라 원래 로고를 살린 배지, 단색 각인, 이니셜 아이콘을 만들 수 있습니다. 선택한 팔레트·강조색·모서리를 사용해 기기에서 SVG를 생성하며 API 키가 필요하지 않습니다. 적용한 아이콘은 마시멜로 앱 서랍·독·창 목록에 표시되고, 앱마다 원래 아이콘으로 돌릴 수 있습니다.

실험실의 앱 프로필은 Qt Widgets·GTK 3의 표준 컨트롤에 색상·밝기·강조색·모서리를 적용합니다. 저장한 프로필은 다음에 마시멜로에서 앱을 열 때 사용하며, **이 설정으로 실행**으로 따로 시험할 수도 있습니다. 자체 화면을 그리는 앱이나 샌드박스·D-Bus 실행은 지원 범위가 다릅니다. 지원 사유를 화면에 표시하고 기존 앱 설치 파일은 바꾸지 않습니다. [아이콘 생성과 실험실 사용법](docs/APP-LAB.ko.md)

![앱 실험실의 실제 Qt offscreen 렌더](art/App-Lab.png)

## 비가 내리고 눈이 쌓이는 배경

**제어 센터 → 날씨와 배경**에서 지역을 검색하고 날씨 위젯을 설정합니다. 실시간 모드는 Open-Meteo의 기상 모델 자료를 사용하며, 수동 모드에서는 인터넷 없이 맑음·구름·비·눈·뇌우·안개를 고를 수 있습니다. 비가 오면 빗줄기와 물결, 눈이 오면 눈송이와 쌓이는 눈, 맑으면 햇빛과 느린 구름이 나타납니다. 밤에는 달과 별로 바뀝니다. 눈의 누적과 녹음은 화면 효과입니다.

기본 테마 설치에 포함된 **마시멜로 날씨·움직이는 배경**을 Plasma의 바탕화면 또는 잠금화면 배경 유형에서 선택하면 같은 장면을 실제 배경으로 사용할 수 있습니다. 로컬 GIF와 Qt Multimedia가 지원하는 동영상의 무음 반복도 지원합니다. 움직임 줄이기·숨김·애니메이션 끄기에서는 재생을 멈춥니다. 지역과 날씨 요청 허용은 셸 위젯·바탕화면·잠금화면이 각각 설정하고, 셸에서 고른 날씨 장면·움직임·강도는 날씨 장면 모드의 배경이 따릅니다. [날씨·잠금화면·애니메이션 배경 사용법](docs/WEATHER.ko.md)

![공용 날씨 장면의 낮과 밤 Qt offscreen 렌더](art/Weather-Scenes.png)

## 앱 안쪽까지

| 화면 | 적용 범위 |
| --- | --- |
| Plasma·KDE 앱 | 색상 스킴, 독과 팝업, 원본 앱·폴더 아이콘, 시스템이 그리는 창 장식 |
| Qt Widgets | 선택형 실행기로 버튼·입력·탭·메뉴·선택색과 아래쪽 그림자 적용. Dolphin을 실제 창으로 검증했습니다. [Qt 앱](apps/README.ko.md) |
| GTK 3 | 선택형 실행기로 네 팔레트와 GTK 컨트롤을 적용합니다. [GTK 3 앱](apps/gtk3/README.ko.md) |
| Firefox·Chromium | 탭·도구 모음·주소창의 색을 맞추는 정적 테마 8종입니다. [브라우저별 사용법](apps/browser/README.ko.md) |
| 자체 화면을 그리는 앱 | 웹 콘텐츠, Electron·GTK 4/libadwaita, 클라이언트 쪽 제목 표시줄, 원격·샌드박스 앱은 각 앱이 허용하는 스타일 범위를 따릅니다. |

터치 셸의 앱 테마 옵션을 켜면 지원 목록의 로컬 Qt 앱을 앱 서랍에서 선택한 색으로 실행합니다. 앱마다 이미 실행 중인 창으로 요청을 전달하는 방식이 다릅니다. [앱 서랍의 실행 조건](companion-shell/app-launch/integration.md)

앱 실험실에서 별도로 저장한 프로필은 해당 앱의 실행에 우선합니다. 기본 실행으로 원복하면 기존 전체 앱 테마 옵션을 다시 따릅니다.

## 잠금 화면·창 전환·알림

- **잠금 화면**의 배경 플러그인에서 마시멜로를 선택합니다. 암호 입력과 지문 인증 등은 기기의 KDE 잠금 화면이 담당합니다.
- **시스템 설정 → 창 관리 → 작업 전환기**에서 마시멜로를 선택하면 Alt+Tab에서 여러 창의 실시간 미리보기가 한꺼번에 표시됩니다.
- **제어 센터 → 알림 센터**에서 Plasma의 실제 이력을 엽니다. 네이티브 알림 배너와 이력 팝업에는 Plasma의 공통 표면을 사용합니다. [알림 동작](docs/NOTIFICATION-CENTER.ko.md) · [잠금 배경과 작업 전환기](docs/legacy-plasma/SYSTEM-SURFACES.ko.md)
- 독립 세션에서는 Plasma 알림 대신 셸이 알림 서버를 직접 맡습니다. KWin 이외 컴포지터에서는 KDE 잠금 화면 대신 swaylock 또는 선택형 마시멜로 잠금 화면을 사용합니다. [독립 세션 잠금](docs/STANDALONE.ko.md#독립-세션-잠금) · [알림 센터의 독립 세션 동작](docs/NOTIFICATION-CENTER.ko.md)

## 직접 바꾸기

[디자인 가이드](docs/DESIGN.ko.md)에는 모서리·정렬 기준, 터치 크기, 네 가지 색과 한글 서체, 눌림·복귀 시간, 실제 화면에서 확인할 장면을 담았습니다. [공통 치수](source/design.json), [팔레트](source/palettes.json), [아이콘 원본](source/build_icons.py), [벽지 원본](art/Strawberry-Landscape.svg)을 편집할 수 있습니다.

```sh
python3 source/build_design.py
python3 source/build_theme.py
python3 tests/verify.py
```

선택형 스타일은 각 폴더의 생성기로 다시 만듭니다. 글꼴·아이콘 원본 라이선스와 편집 범위는 [제삼자 자료](THIRD_PARTY.md)와 [라이선스](LICENSE)에 있습니다. 개발 중인 전용 컴포지터 `compositor/`만 GPL-3.0-or-later이고 셸·데몬과 나머지는 MIT입니다. [컴포지터](docs/COMPOSITOR.ko.md) · [기여 안내](CONTRIBUTING.md)

## 제거하기

그래픽 시작 화면의 **도움말과 선택 기능 보기 → 원래 화면으로 돌아가기**에서 이전 테마 선택과 제거 순서를 확인할 수 있습니다. 파일 제거와 이전 화면 선택은 별도 단계입니다. 명령어로 관리하는 경우에는 다음 순서를 따릅니다.

1. 다른 전역 테마·아이콘·창 장식·배경을 선택합니다. 선택형 셸을 실행 중이면 종료합니다.
2. 추가한 네이티브 패널을 지우려면 편집 모드에서 각각의 패널 설정을 열어 **패널 삭제**를 선택합니다.
3. 아래 명령으로 설치 기록을 확인하고 리소스를 제거합니다.

```sh
python3 manage.py remove
python3 manage.py remove --apply
python3 touch_session.py remove --apply
```

같은 이름의 기존 파일이 있으면 설치를 멈춥니다. 설치 뒤 사용자가 직접 수정하거나 파일을 더한 항목(시스템 설정의 색상 편집 포함)은 `보존`으로 표시하고 지우지 않은 채 나머지만 제거합니다. 시스템 설정에서 이미 삭제한 항목은 `이미 없음`으로 표시하고 건너뜁니다. 제거하지 않고 삭제한 항목만 되살리려면 `python3 manage.py install --apply`를 다시 실행하세요. 선택형 셸 환경설정은 `$XDG_CONFIG_HOME/marshmallow-touch.json`(기본 `~/.config/marshmallow-touch.json`)에 저장합니다. 보관할 필요가 없을 때 이 파일과 압축을 푼 폴더를 지울 수 있습니다.

## 호환성과 검증 현황

저장소는 Qt 6.12.1 offscreen(`tests/qml/tst_*.qml` 121개 스위트) · Node.js(`tests/test_*.js` 303개 파일) · Python · Rust(standalone/compositor) 단위 및 프로토콜 검사를 핵심 8개 도메인 워크플로우와 시작 성능·UI 증거 워크플로우를 포함한 총 **41개 GitHub Actions CI 워크플로우**(`.github/workflows/`)로 검증합니다. [전체 검증 기록](VERIFICATION.md)과 [과거 인수인계 기록](docs/archive/HANDOFF-2026-12-06.ko.md)에는 offscreen/모의 서비스 검사, 중첩 Wayland(`ext-toplevel` / Hyprland 0.57.2 `--probe`) 결과, 그리고 실기기(물리 태블릿 터치·회전·GPU 프레임·하드웨어 DRM/PAM/Polkit)에서 아직 남아 있는 검증 항목을 구분해 기록했습니다. Aurorae v2, Qt Multimedia 코덱, PySide6 등 시스템 패키지의 제공 여부는 배포판마다 다릅니다. [KDE 테마 규격](https://develop.kde.org/docs/plasma/theme/theme-details/) · [Plasma 패널 스크립팅](https://develop.kde.org/docs/plasma/scripting/api/)
