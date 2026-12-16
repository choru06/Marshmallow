# 기여 안내 / Contributing

## AI 코딩 도구 / AI coding tools

Codex·Claude Code·Antigravity가 함께 사용하는 프로젝트 스킬은 [스킬 안내](.agents/README.ko.md)에 있습니다. Qt/QML·디자인·모션·Rust·디버깅·검증 스킬 13개를 고정 버전으로 관리합니다. 프로젝트 기준은 [AGENTS.md](AGENTS.md)를 따르며, 스킬 파일과 연결 경로는 `python3 -B .agents/verify_skills.py`로 검사할 수 있습니다.

## 로컬 검사 / Local checks

Linux에서 저장소 루트의 명령을 실행하세요. 검사는 임시 프로필에 설치하고 제거하며, Python 표준 라이브러리만 사용합니다.

From the repository root on Linux, run the checks below. They install and remove the theme in a temporary profile using the Python standard library.

```sh
python3 -B tests/verify.py
python3 -B tests/test_security.py
python3 -B tests/test_system_surfaces.py
python3 -B tests/test_start_here.py
node --test tests/test_*.js
```

셸 UI를 바꿀 때에는 Qt 6 Quick Test 또는 PySide6가 필요합니다. CI는 PySide6-Essentials 6.12.1을 별도 환경에 설치하고 다음 검사를 필수로 실행합니다. 오프스크린 소프트웨어 렌더링도 Qt가 연결하는 시스템 GL/EGL 라이브러리가 필요하며, Ubuntu에서는 `libgl1 libegl1`을 설치합니다. `--require-runtime`은 런타임이 없을 때 검사를 통과시키지 않고 실행 진단을 출력합니다.

```sh
python3 -B tests/shell_components.py --require-runtime
python3 -B tests/test_memo_input.py --require-runtime
QT_QPA_PLATFORM=offscreen python3 -B tests/test_start_here_ui.py
```

`shell_components.py`는 `tests/qml/tst_*.qml` 전체를 자동으로 찾습니다. 서로 다른 PR에서 같은 이름으로 만든 검사는 의도를 보존해 별도 파일로 남겨 주세요. 특정 회귀를 수정하는 동안에는 `--suite 이름`으로 좁혀 실행할 수 있으며, 최종 통합 후보에서는 전체 검사를 실행합니다. 각 검사는 별도 프로세스와 임시 폴더에서 돌기 때문에 기본적으로 사용 가능한 CPU 수만큼 동시에 실행하고, 결과는 검사 이름 순서대로 출력합니다. 순서대로 하나씩 돌리려면 `--jobs 1`을 쓰세요. 검사마다 `Suite time:` 줄로 걸린 시간을 남깁니다. 런타임 탐색 실패, 실행된 테스트가 없음, QML 경고는 CI 실패로 처리합니다. 예외는 Qt 내부 순서 경합에서 나오는 `QWARN  : <함수>() QUnifiedTimer::stopAnimationDriver: driver is not running` 한 문장뿐이며, `tests/qml_test_result.py`가 이 전체 문장과 정확히 같은 줄만 알려진 경고로 분류합니다. 이 경고는 프로젝트 QML의 결함이 아닙니다. 최상위 애니메이션이 시작 직후 취소되어 `QQmlAnimationTimer::startAnimations` 호출만 대기열에 남은 상태에서 마지막 애니메이션이 끝나면, `QQmlAnimationTimer::stopTimer`가 `QUnifiedTimer::stopTimer`를 대기열에 넣습니다. 그 사이에 `Timer`나 `PauseAnimation` 같은 일시정지 전용 작업이 시작되면 남아 있던 `startAnimations`가 `QUnifiedTimer::pauseAnimationTimer`로 드라이버를 먼저 멈추고, 뒤늦게 실행된 `stopTimer`가 이미 멈춘 드라이버를 다시 멈추려다 이 경고를 남깁니다. 타이머는 그대로 동작합니다(Qt 6.10.3·6.12.1에서 확인, `tests/qml/tst_qt_animation_timer_race.qml`이 두 Qt에서 결정적으로 재현). 접두사나 비슷한 문장, 다른 `QWARN`, `file:`·`qrc:` 줄은 여전히 실패이고, 허용한 줄도 로그에 남기며 `Tolerated Qt warnings:` 줄에 개수를 출력하므로 늘어나면 확인할 수 있습니다. 이 경합을 피하려고 제품 QML을 바꾸거나 모든 검사의 애니메이션 시간을 바꾸지 않습니다. Node 검사도 `tests/test_*.js` 전체를 실행해 기존 개인화·새 재질·설정 이전 검사가 함께 남도록 합니다.

기준 경로는 독립 세션(`companion-shell/standalone/`, Rust 데몬)입니다. Rust 데몬을 바꿨다면 CI(`.github/workflows/standalone-rust.yml`)와 같은 다음 검사를 실행하세요. 지원 Rust 버전은 `companion-shell/standalone/rust/Cargo.toml`의 `rust-version`을 따르며, 최신 예제 때문에 올리지 않습니다. 독립 세션의 실제 컴포지터 연결은 중첩 Hyprland 같은 가상 Wayland 세션이나 실기기에서 `sh companion-shell/standalone/start.sh --probe`로 확인하고, offscreen 검사와 구분해 보고합니다.

```sh
cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml
```

설치 목록을 직접 확인하려면 임시 데이터 경로를 지정하세요. / To inspect the planned files and try the installer yourself, use a temporary data directory.

```sh
(
  set -eu
  profile=$(mktemp -d)
  trap 'rm -rf -- "$profile"' EXIT
  python3 manage.py install --data-home "$profile/share"
  python3 manage.py install --apply --data-home "$profile/share"
  python3 manage.py remove --apply --data-home "$profile/share"
)
```

## 변경 제안 / Reporting a change

- 변경 이유와 재현 절차, 검사 결과를 적어 주세요. / Describe the reason for the change, steps to reproduce and check results.
- 화면·입력 변경은 한글 표시, 가로·세로 배치, 주요 터치 영역(최소 48×48 논리 px), 움직임 줄이기 중 확인한 항목을 적어 주세요. 실기기와 가상 화면을 구분해 주세요. / For UI changes, report which checks you ran for Korean text, both orientations, primary touch targets (at least 48×48 logical px) and reduced motion. Identify the physical device or virtual display used.
- 공유할 캡처와 로그에서 사용자 이름, 개인 경로, 창 제목을 가려 주세요. / Redact usernames, personal paths and window titles from screenshots and logs.

## 셸 개인화 검사 / Shell personalization checks

커스터마이징·위젯·아일랜드를 바꿨다면 위에서 안내한 `node --test tests/test_*.js`(순수 설정 스키마)와 `python3 -B tests/shell_components.py --require-runtime`(실제 QML·포인터·키보드·합성 터치, 모의 서비스 대역)을 모두 통과하는지 확인하세요. Qt 6 `qmltestrunner`가 없으면 별도 Python 가상 환경에 `PySide6-Essentials==6.12.1`을 설치할 수 있으며, 기본 설치·제거 검사는 계속 Python 표준 라이브러리만 필요합니다.

새 화면의 사용법과 실제로 확인한 범위는 [개인화 안내](docs/PERSONALIZATION.ko.md)(전체 구조는 [문서 목차](docs/README.ko.md))에 기록합니다. Quickshell·KWin이 있는 환경에서는 `python3 -B tests/shell_smoke.py --require-runtime`도 실행하고, 네이티브 세션 검사를 하지 못했다면 PR에 명시하세요. GitHub 호스트 실행기에는 두 도구가 없어 CI는 이 검사를 실행하지 않습니다. 새 `tests/test_*` 파일은 워크플로에 추가해야 `tests/test_ci_coverage.py`를 통과합니다.

기존 검증 기록의 실행 환경과 범위를 확인하세요([검증 기록](VERIFICATION.md) · [2026-12-06 인수인계 기록](docs/archive/HANDOFF-2026-12-06.ko.md) · [초기 통합 기록](docs/archive/INTEGRATION-REVIEW.ko.md)). 모의 서비스가 있는 Qt 검사, 가상 Wayland 세션, 물리 기기 검사를 구분하고 실행하지 않은 검사를 통과 수에 포함하지 않습니다.

## 전용 컴포지터 및 CI 워크플로우 / Dedicated compositor & CI workflows

차기 주력 컴포지터를 목표로 개발 중인 [`compositor/`](compositor)를 변경했다면 아래 명령으로 0단계 빌드와 단위·headless 프로토콜 검사를 실행하세요. 지원 Rust 버전은 `compositor/Cargo.toml`의 `rust-version`(`1.80.1`)을 따르며, CI(`.github/workflows/compositor.yml`)에서는 `RUSTFLAGS="-D warnings"`와 `cargo +1.80.1 build`를 함께 확인합니다. 시스템 의존 패키지(`pkg-config`, `libwayland-dev`, `libxkbcommon-dev`, `libpixman-1-dev`, `libegl-dev`, `xkb-data`)가 필요합니다.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml
```

Quickshell(`qs`), `dbus-daemon`, PySide6가 있는 Linux에서는 독립 세션의 실제 셸과 계산기도 함께 확인할 수 있습니다. 아래 검사는 별도 홈과 세션 버스에서 두 개의 가상 출력을 만들고 각 독의 페이지, 창 이동, 전체 화면·최대화 복원, 작업 공간 전환과 종료를 확인합니다. 실기기 DRM·입력 장치 검사는 별도로 진행합니다.

```sh
cargo build --locked --manifest-path compositor/Cargo.toml
cargo build --locked --manifest-path companion-shell/standalone/rust/Cargo.toml --bin marshmallow-daemon
MARSHMALLOW_COMPOSITOR_BIN="$PWD/compositor/target/debug/marshmallow-compositor" \
MARSHMALLOW_DAEMON="$PWD/companion-shell/standalone/rust/target/debug/marshmallow-daemon" \
python3 -B tests/shell_smoke.py --marshmallow-headless --require-runtime
```

공통 `CARGO_TARGET_DIR`을 사용한다면 두 실행 파일 경로를 그 디렉터리에 맞게 바꾸세요. 두 실행 파일이 `PATH`에 있으면 경로 지정은 생략할 수 있습니다.

저장소의 GitHub Actions 워크플로우(`.github/workflows/*.yml`)는 아래 **핵심 도메인 워크플로우 8개**와 시작 성능·GUI·디저트 UI 증거 검증 워크플로우 33개(`mallow-compat-gui.yml`, `files-*-startup.yml`, `native-startup-*.yml`, `atelier-evidence.yml`, `foam-rail-evidence.yml`, `state-marks-cadence.yml`, `sugar-*-evidence.yml`)를 합쳐 총 **41개**입니다.

| 핵심 워크플로우 | 주요 검사 대상 |
| --- | --- |
| `.github/workflows/check.yml` | 포털 D-Bus/픽커/캡처, 디자인 토큰 생성물, 보안·표면·시작 도구, 즐겨찾는 폴더 |
| `.github/workflows/compositor.yml` | 전용 컴포지터(`compositor/`) 0단계 단위·headless 테스트, Rust MSRV 1.80.1 빌드, QEMU 게스트(virtio-gpu)의 네이티브 세션 KMS·VT·핫플러그 시험 |
| `.github/workflows/everyday-tools.yml` | 독립 설치, 도구·날짜 계산(JS), 캡처·업데이트·doctor, 도구·날짜·캡처 Qt/QML UI |
| `.github/workflows/mallow-ai-foundation.yml` | `mallow_agent` 프로토콜·OpenAI 어댑터·CU0·미리보기 패널 UI |
| `.github/workflows/mallow-compat.yml` | `apps/compat` 앱 호환성 플래너·CLI(`doctor`, `budget`, `catalog list`)·단위 테스트 |
| `.github/workflows/native-apps.yml` | `apps/native` MallowKit·카탈로그 18종 앱(파일·메모·계산기·작업 관리자 등)·독립 번들 설치 스모크 |
| `.github/workflows/runtime-recovery.yml` | 독립 세션 Rust 데몬(`private_bus_` 포함), 시작 가드·복구 UI, 잠금·절전·Wi-Fi·최근 파일 |
| `.github/workflows/standalone-rust.yml` | `companion-shell/standalone/rust/` 프로토콜 테스트, `StandaloneLogic.js`, `start.sh` 구문 |
