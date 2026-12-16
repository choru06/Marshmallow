# 마시멜로 검증 기록

## 저장소 검증 자산 및 문서 무결성 기준 — 2026-12-13 (`main` PR `#2166` 이후)

현재 개발·검증 기준은 Quickshell QML 셸과 Rust 데몬(`companion-shell/standalone/`)을 사용하는 **독립 Wayland 세션**이며, 차기 주력 컴포지터를 목표로 **전용 컴포지터 [`compositor/`](compositor) (`marshmallow-compositor`)** 도 함께 검증합니다. KDE Plasma 6 경로는 제거 예정 호환 레이어로만 유지됩니다. 전체 문서 구조는 [문서 목차 (`docs/README.ko.md`)](docs/README.ko.md), 제품 개요는 [README.md](README.md)를 참고하세요.

### 저장소 테스트 · CI · 문서 자산 실측 현황 (`2026-12-13`)

| 구분 | 경로 | 현재 저장소 실측 규모 |
| --- | --- | --- |
| GitHub Actions CI 워크플로우 | `.github/workflows/*.yml` | **41개** (핵심 도메인 8개 + 앱 시작 성능·GUI·디저트 UI 증거 검증 33개) |
| Qt Quick / QML 테스트 스위트 | `tests/qml/tst_*.qml` | **121개** 스위트 (`tests/shell_components.py --require-runtime` 자동 탐색) |
| 순수 JavaScript 단위 테스트 | `tests/test_*.js` | **303개** 테스트 파일 |
| 루트 Python 테스트 | `tests/test_*.py` (+ `tests/verify.py`) | **137개** `test_*.py` 파일 |
| 네이티브 앱 Python/QML 테스트 | `apps/native/tests/test_*.py` | **298개** 테스트 파일 (`apps/native` 카탈로그 18종 대상) |
| 프로젝트 공용 에이전트 스킬 | `.agents/skills/*/SKILL.md` | **13개** 고정 버전 스킬 (`.agents/skills.lock.json`) |
| 저장소 마크다운 문서 (스킬 제외) | 루트 6개 + `docs/` 189개 + 컴포넌트 14개 | 총 **209개** 마크다운 문서 (`docs/README.ko.md` 및 하위 목차 100% 색인) |

### 문서 구조 정비 시 직접 확인한 무결성 검사 (`2026-12-13`)

- **상대 마크다운 링크·고아 문서 점검**: 스킬 벤더링 폴더를 제외한 전체 마크다운 문서 **209개**(상대 링크 1377개) 전수 확인 결과 **끊긴 링크 0건**, 미연결 고아 문서 **0건**(`docs/research/` 90편 및 `docs/` 상위 32개 항목 100% 색인).
- **디자인 생성물·CI 등록·블록 레이아웃 스키마 검사**: `python -B source/build_design.py --check` 통과(종료 코드 0), `python -B tests/test_ci_coverage.py` **4 passed**, `node --test tests/test_block_layout.js` **14 passed**, 번들 매니페스트(`touch_session.py`, `compositor/package-laptop.sh`) 및 `mallow_agent/panel.py` 문서 계약 경로 전수 일치, `git diff --check` 공백 오류 0건.
- *(참고)* Qt/Wayland/Rust 데몬 및 POSIX 전용(`fcntl`, `PySide6`, `qmltestrunner`) 실행 검사는 Linux 환경 및 GitHub Actions CI 게이트 대상이며, Windows 호스트 문서 정비 세션에서는 미실행으로 구분합니다.

---

## 이전 로컬 통합 스냅샷 — 2026-12-06 (`main df8ca143`)

아래 표는 `2026-12-06` (`df8ca143`, [초기 인수인계 기록](docs/archive/HANDOFF-2026-12-06.ko.md)) 시점에 Linux 로컬 환경에서 직접 실행해 확인한 스냅샷입니다. 이후 추가된 PR `#298`~`#2166`의 신규 스위트는 위 CI 워크플로우(41개)를 기준으로 검증합니다.

### 로컬 직접 실행 결과 (`2026-12-06`, Linux `df8ca143`)

| 영역 | 실행 명령 | 직접 확인한 결과 |
| --- | --- | --- |
| QML 컴포넌트·대역 | `python3 -B tests/shell_components.py --require-runtime` (`qmltestrunner`) | **79 suites passed / 0 failed** (79 discovered, 경고 실패 0) |
| 빠른 도구 UI | `python3 -B tests/test_everyday_ui.py` · `tests/test_date_ui.py` (`qmltestrunner`) | 도구 **49 passed** (2 suites) · 날짜 **17 passed** (1 suite) |
| 전용 컴포지터 (0단계) | `cargo test --locked --manifest-path compositor/Cargo.toml` | 단위 **107 passed** + `headless` 프로토콜 **9 passed** (총 **116 passed**, 0 failed) |
| 독립 세션 Rust 데몬 | `cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml` | 기본 **73 passed** (`lib` 35 + `main` 37 + `session_epoch` 1) + `private_bus_ -- --ignored` **22 passed** (총 **95 passed**, 0 failed) |
| JavaScript 로직 | `node --test tests/test_*.js` · `node --test tests/test_note_editor.js` | 전체 `test_*.js` **519 passed / 0 failed / 0 skipped** (`test_note_editor.js` 0 failed) |
| 네이티브 앱 · Compat | `unittest discover` (`apps/native/tests` 오프라인 · `apps/compat/tests`) | 네이티브 오프라인 **158 passed** (노트 46 + 프로세스 67 + 코어/인텐트/패키지/런처 45) · `apps/compat` **46 passed** |
| Mallow AI (mock/CU0) | `test_mallow_agent.py` · `test_mallow_openai.py` · `test_mallow_computer_use.py` | **13 + 6 + 8 passed** (총 **27 passed**, 0 failed) |
| 설치·복구·보안·점검 | `verify.py` · `test_standalone_install.py` · `test_touch_update.py` · `test_doctor.py` · `test_security.py` · `test_system_surfaces.py` · `test_start_here.py` · `test_favorite_folders.py` · `test_bridge_protocol.py` · `test_recent_files.py` · `test_wifi_nearby.py` · `test_native_lock.py` · `test_session_start_guard.py` · `test_start_guard_launcher.py` · `test_recovery_ui_model.py` · `test_sleep_guard.py` · `test_settings_rescue.py` · `test_pairing_state.py` · `test_window_state_feed.py` · `test_capture.py` | 각각 **23, 14, 52, 27, 20, 12, 29, 4, 59, 27(skipped 1), 20, 9, 8, 3, 8, 13, 10, 20, 7, 35 passed** (`0 failed`) |
| 문서·스킬·생성물·링크 | `.agents/verify_skills.py` · `source/build_design.py --check` · `test_ci_coverage.py` · 상대 링크·공백 점검 | 스킬 8개(43파일·16별칭) 통과, 디자인 일치, CI 커버리지 2 passed, 마크다운 121개 상대 링크 끊김 0 · `git diff --check` 통과 |

### 로컬 미실행 / 환경 제약 및 CI 범위

- **PySide6 Python 바인딩 부재 범위**: 현재 로컬 시스템 Python에 `PySide6` 패키지가 설치되어 있지 않아 `test_start_here_ui.py` (**13 skipped**) 및 PySide6 전용 UI/QML 검사(`test_capture_qml.py --require-runtime`, `test_mallow_panel.py`, `test_recovery_ui_qml.py`, `apps/native/tests/test_qml.py`)는 로컬에서 실행하지 못했습니다. 해당 검사는 GitHub Actions에서 `PySide6-Essentials==6.12.1`을 설치해 실행합니다.
- **실기기·세션 미검증 범위**: 물리 태블릿 터치·화면 회전·한글 가상 키보드, 다중 물리 출력 핫플러그, GPU 프레임/전력 프로파일링, 실제 하드웨어 DRM/NVIDIA/Intel/BlueZ/Wi-Fi/PAM/Polkit 동작, `compositor/` 1~6단계(DRM/libseat·XWayland·ScreenCast 포털)는 offscreen/headless 단위 검사로 대체하지 않는 별도 실기 검증 범위입니다.
- **GitHub Actions CI 워크플로우 (8개)**: [`check.yml`](.github/workflows/check.yml), [`compositor.yml`](.github/workflows/compositor.yml), [`everyday-tools.yml`](.github/workflows/everyday-tools.yml), [`mallow-ai-foundation.yml`](.github/workflows/mallow-ai-foundation.yml), [`mallow-compat.yml`](.github/workflows/mallow-compat.yml), [`native-apps.yml`](.github/workflows/native-apps.yml), [`runtime-recovery.yml`](.github/workflows/runtime-recovery.yml), [`standalone-rust.yml`](.github/workflows/standalone-rust.yml).

---

## 과거 검증 기록 (2026-12-01 ~ 2026-12-03, 역사적 스냅샷)

아래 기록은 `df8ca143` 이전 시점(`095f32a`~초기 통합)의 기록이며 현재 통합본의 통과 수와 합산하지 않습니다.

### 실패 경로 코드 리뷰 — 2026-12-03

설정 원본 보존, 알림 위젯 소유권, 실행 실패 복구, SVG 입력 검사와 최신 main 통합의 재현·수정·검증 범위는 **[코드 리뷰 기록](docs/archive/CODE-REVIEW-2026-12-03.ko.md)**에 있습니다. 이전 기록의 통과 수와 합산하지 않습니다.

## 현재 통합 후보 — 2026-12-02

PR #1~#5와 그래픽 시작 안내를 함께 반영한 후보의 최신 결과는 **[통합 검토와 검증 기록](docs/archive/INTEGRATION-REVIEW.ko.md)**에 있습니다. 설정 이전, 테스트 이름 충돌, 작업 대기열, 알림·터치 입력의 연결을 통합본에서 다시 확인합니다. 새 초보자 화면은 [처음 시작하기](docs/GETTING-STARTED.ko.md)와 [제품 방향](docs/PRODUCT-DIRECTION.ko.md)에 정리했습니다.

이번 환경은 **Qt/PySide6 6.12.1, offscreen·software**입니다. `qs`와 실제 Plasma/KWin 세션이 없어 네이티브 셸 검사는 건너뛰었으며, 아래의 과거 가상 세션 기록이 이번 후보의 전체 실행을 보장하지 않습니다. 검사 수는 초기화·정리 포함 여부와 함께 최신 기록에서 확인해 주세요.

## 아래 기록의 기준

아래 절은 각 PR과 기존 기준판에서 남긴 **과거 검증 기록**입니다. 실행 날짜가 같아도 서로 다른 코드와 환경을 대상으로 하므로 합산해 현재 통합본의 통과 수로 사용하지 않습니다.

기존 기준판: 2026-12-01, KDE Plasma 6.8.3·Qt 6.12.1·Wayland. 설치 시험과 실제 셸 시험에는 임시 사용자 프로필을 사용했습니다. 시험용 KWin은 독립 D-Bus와 가상 출력을 사용했습니다.

## 2026-12-02 개선 검증

이번 변경은 Linux의 **Qt 6.12.1 / PySide6** 오프스크린 렌더러에서 검증했습니다. 이전의 가상 KWin 기록과 구분하며, 이번에는 전체 Plasma·Quickshell 세션을 다시 실행하지 않았습니다. 변경 내용, 재현 명령, 실제 컴포넌트 캡처와 남은 확인 범위는 [개선 검증 기록](docs/archive/IMPROVEMENTS.ko.md)에 있습니다.

- 기존 설치·생성물 검사 15개, 보안 회귀 검사 16개, 시스템 표면 검사 2개가 통과했습니다.
- 검색·수식·알림·설정·작업 큐 JavaScript 검사 16개가 통과했습니다.
- 실제 Qt 컴포넌트 검사 44개와 실제 한글 IME 이벤트를 쓰는 메모 검사 4개가 통과했습니다.
- 기본·호버·누름·포커스 상태의 8개 팔레트, 최소 48px 조작 영역, 좁은 설정 화면과 가로·세로 앱 격자를 확인했습니다.
- `tests/shell_smoke.py`는 `qs`가 없어 명시적으로 건너뛰었습니다. 실기기의 소리·밝기·블루투스 변경, 전체 알림 서비스와 Spectacle 촬영은 별도 통합 검사가 필요합니다.

## 2026-12-02 모션 조절 흐름·저장·중단 처리 후속 개선

스튜디오의 고정 미리보기, 조절 위치 복원, 20단계 되돌리기·다시 적용, 레시피 이름 연결을 추가했습니다. Quickshell FileView의 실제 소스와 저장 동작을 대조해 같은 값을 다시 선택한 뒤 이후 저장이 멈추는 문제, 실패한 값의 재시도와 완료 콜백 중 다음 저장을 시작하는 문제를 수정했습니다.

| Qt Quick 검사 | 결과 |
| --- | --- |
| 섬·마스코트·네이티브 Qt 창 숨김 | 16 passed |
| 기존 컴포넌트 | 9 passed |
| 독·실행 중 방향 전환 | 19 passed |
| 공통 제스처 | 16 passed |
| 앱 보관함 | 21 passed |
| 모션 조합·비동기 저장·변경 이력 | 26 passed |
| 실제 컨트롤의 모션 소비 | 10 passed |
| 모션 스튜디오·미리보기 | 25 passed |
| 알림 카드 | 20 passed |
| 패널·실행 중 방향 전환 | 21 passed |
| 좁고 짧은 화면의 알림 팝업 목록 | 10 passed |
| 열린 창·두 창 배치 전환 | 12 passed |
| **합계** | **205 passed, 0 failed, 0 skipped**, QML 경고 없음 |

실행 환경은 **PySide6 / Qt 6.12.1, offscreen 플랫폼, software 렌더러**입니다. 12개 suite의 초기화·정리 24건을 포함한 Qt 집계이며, 이를 제외하면 데이터 행을 포함한 **181개 테스트 사례**입니다. `python3 -B tests/verify.py`의 **15개 검사**, 디자인 생성물 일치와 diff 검사도 통과했습니다. `python3 -B tests/shell_smoke.py`는 `qs` 실행기가 없어 건너뛰었습니다.

추가 검증은 다음 경계를 다룹니다.

- FileView 테스트 대역에 동일 텍스트의 무신호 반환, 실패한 쓰기의 캐시 변경, 완료 콜백 중 재진입 작업의 신호 유실, 비동기 완료를 반영했습니다. 실제 Config에서 같은 리듬 재선택 뒤 다음 변경, 같은 실패 값 재시도, 대기 중인 최신 설정 보존, 실패한 되돌리기 재시도를 검사합니다. 이전 대역은 모든 쓰기에 완료 신호를 보내 이 차이를 드러내지 못했습니다.
- 느린 저장 중 두 번 조절해도 손잡이는 가장 최근 요청에 머물며, 최종 실패 때만 적용된 값으로 돌아갑니다. 불러오기 실패·복구가 있어도 다른 저장 레시피 이름을 잘못 사용하지 않습니다. 변경 이력은 성공한 모션 변경만 기록하고 접근성·보관함·다른 설정을 보존합니다.
- 실제 독·패널·미리보기에서 서로 다른 진입·퇴장 축을 선택한 뒤 중간에 닫기·다시 열기를 수행합니다. 직전과 직후의 x/y/scale/opacity 연속성과 최종 목표값을 검사합니다. 두 창 배치 화면은 페이드 끄기·부분 페이드·스프링 위치 변화를 따로 검사합니다.
- 실제 Qt Window를 숨겼을 때 내부 Item의 visible이 그대로여도 장식 반복·확장·포커스 요청·누르고 있던 제어가 정리되는지 검사합니다. 이는 offscreen QQuickWindow 시험이며 Wayland 컴포지터의 키보드 초점 승인까지 검사한 것은 아닙니다.
- 실제 ToastStack의 네이티브 선언만 Qt Window fixture로 바꿔 320px·360px 폭과 640×240 짧은 출력을 검사합니다. 네 개 알림을 실제 터치로 세로 스크롤해 마지막 48px 작업 버튼을 누르고, 가로 스와이프와 구분합니다. 긴 카드의 일곱 작업 버튼, 화면 밖 알림의 읽기 시간, 회전·삭제 후 스크롤과 입력 마스크 좌표도 검사합니다.

![옆에 고정된 미리보기를 보면서 모션 조절](art/Motion-Tuning.png)

[전체 스튜디오](art/Motion-Studio.png) · [320px 조절 화면](art/Motion-Studio-Compact.png) · [최신 움직이는 미리보기](art/Motion-Recipes.gif)

네이티브 Quickshell/KWin 실행, Wayland 입력 마스크 전달, OnDemand 키보드 초점 승인, 실제 태블릿의 배율·가상 키보드·프레임 시간·전력 소모는 계속 실기기 확인 범위입니다. 이번 수정에서 해당 환경을 직접 검증한 것으로 주장하지 않습니다.

## 2026-12-02 디저트 모션 스튜디오 확장

기본 리듬 5종 × 디저트 질감 8종, 숫자 조절 16개, 사용자 레시피 4개와 실제 셸 적용을 추가했습니다. 이번 검사는 **PySide6 / Qt 6.12.1, offscreen 플랫폼, software 렌더러**에서 실행했습니다. 아래의 과거 네이티브 검증과 실행 환경을 구분합니다.

| Qt Quick 검사 | 결과 |
| --- | --- |
| 섬·마스코트·장식 반복 | 12 passed |
| 기존 컴포넌트 | 9 passed |
| 독·패널 외부 전환·고정 앱 아이콘 | 18 passed |
| 공통 제스처 | 16 passed |
| 앱 보관함 | 21 passed |
| 모션 조합·설정 저장·곡선 | 16 passed |
| 실제 컨트롤의 모션 소비 | 10 passed |
| 모션 스튜디오·미리보기 | 17 passed |
| 알림 | 20 passed |
| 패널 내부·손잡이·화면 이동 | 20 passed |
| 열린 창 목록 | 10 passed |
| **합계** | **169 passed, 0 failed, 0 skipped**, QML 경고 없음 |

11개 suite의 초기화·정리 22건이 Qt 집계에 포함되며, 실제 테스트 함수는 **147개**입니다. 최종 통합 상태에서 `python3 -B tests/shell_components.py --require-runtime`을 한 번에 실행한 결과입니다. 별도로 `python3 -B tests/verify.py`의 **15개 검사**, `python3 source/build_design.py --check`, `git diff --check`도 통과했습니다. `python3 -B tests/shell_smoke.py`는 `qs` 실행기가 없어 건너뛰었습니다.

이번 회귀 검사는 다음 실제 동작을 포함합니다.

- 40개 기본 조합, 각 조절값의 영향과 상한, 이전 설정 불러오기, 레시피 왕복·용량·동일 이름 갱신, 연속 쓰기의 직렬화와 저장 실패.
- 실제 Qt 애니메이션의 스프링 오버슈트와 부드러운 곡선, 별도로 유지되는 단조 투명도 변화. 곡선 이름이나 설정값만 비교하지 않고 중간 프레임 값을 검사합니다.
- 실제 버튼·스위치·구간 선택·음량 막대·독·앱 카드에서 진행 중 레시피 변경, 애니메이션 끄기와 움직임 줄이기, 변경 뒤 다시 조작하기. Qt Behavior의 이전 움직임이 나중에 재개되는 회귀도 포함합니다.
- 터치 드래그와 고정 입력 영역, 눌림과 손끝 따라오기의 합성 6px 제한, 앱 목록의 제한된 순차 등장, 알림 등장 후 읽기 시간, 퇴장 중 변경의 중복 신호 방지.
- 열린 창의 진입·재배치 도중 활성화와 닫기, 두 창 배치 진입, 회전·숨김 처리. 섬·마스코트의 숨김·작은 생동감 끄기·움직임 줄이기에서 반복 종료.
- 320px 너비 설정 화면의 버튼·슬라이더 배치, 키보드 초점의 자동 스크롤, 실제 터치로 슬라이더를 놓았을 때 저장, 접근성 옵션을 보존하는 초기화.

Config와 실제 QML 컴포넌트를 사용하고, 파일·창 목록·알림·셸 서비스는 테스트용 대역으로 격리했습니다. 실제 사용자 설정을 읽거나 쓰지 않습니다. 독 검사에서는 현재 `ScreenShell.qml`의 실제 하위 트리와 상태 함수를 추출하되 네이티브 layer·입력 마스크·외부 서비스는 대역으로 바꿉니다. 따라서 Quickshell·KWin의 입력 전달·창 마스크·실제 장치 성능은 이번 검사로 보장하지 않습니다.

![실제 QML로 렌더링한 모션 스튜디오](art/Motion-Studio.png)

[네 가지 조합의 움직이는 비교](art/Motion-Recipes.gif) · [디저트 선택](art/Motion-Desserts.png) · [세부 조절](art/Motion-Tuning.png) · [320px 화면](art/Motion-Studio-Compact.png)

캡처와 GIF는 실제 QML 화면에 격리된 설정을 적용한 offscreen 렌더입니다. GIF는 800×640, 40ms 간격의 256개 원본 프레임으로 기록했으며 동일 프레임을 합친 10.24초 반복 파일입니다. 제품의 미리보기는 자동 반복하지 않습니다. `tests/render_motion_demo.py`로 다시 만들 수 있고, 프레임 속도 측정 자료는 아닙니다.

실제 태블릿의 100%·150%·200% 배율, Quickshell/KWin 통합, 화면 캡처 시점, 가상 키보드, 실제 프레임 시간·전력 소모는 [모션 안내의 실기기 확인 항목](docs/MOTION-RECIPES.ko.md#확인하기)에 남깁니다.

## 2026-12-02 태블릿 제스처 업데이트

이번 변경은 **PySide6 / Qt 6.12.1, offscreen 플랫폼, software 렌더러**에서 확인했습니다. 아래 네이티브 기록과 다른 실행 환경이며, 실제 Quickshell·KWin 통합 또는 물리 태블릿 검사를 새로 수행한 결과는 아닙니다.

| 검사 | 결과 |
| --- | --- |
| 기존 컴포넌트 | 9 passed |
| 독의 실제 QML 하위 트리 | 14 passed |
| 공통 스와이프 인식기 | 16 passed |
| 앱 보관함 | 16 passed |
| 알림 | 14 passed |
| 패널·손잡이 | 16 passed |
| Qt Quick 합계 | **85 passed, 0 failed, 0 skipped**, QML 경고 없음 |
| `python3 -B tests/verify.py` | **15개 통과** |
| `python3 source/build_design.py --check` | 통과 |
| `git diff --check` | 통과 |
| `python3 -B tests/shell_smoke.py` | `qs` 실행기가 없어 건너뜀 |

Qt의 85건에는 각 suite의 초기화·정리 12건이 포함됩니다. 실제 테스트 함수는 73개입니다. 실제 Qt `touchEvent` 시퀀스로 손가락 입력을 보내고, 마우스·키보드도 함께 검사했습니다. 좁은 손잡이를 첫 이동부터 벗어나는 입력, 두 손가락 취소, 방향 반전, 멈춘 뒤 놓기, 세로 스크롤과의 구분, 드래그 후 잘못된 탭 실행, 회전·설정 변경·작업 중 취소를 포함합니다.

독 검사는 매번 `ScreenShell.qml`의 실제 하위 트리와 상태 함수를 추출해 사용합니다. 네이티브 창·레이어·입력 마스크 선언과 외부 서비스는 시험 대역으로 대체하므로, 실제 compositor의 입력 전달과 키보드 포커스는 이 검사로 보장하지 않습니다. Surface 검사는 내부 페이지를 대역으로 바꾸고 실제 패널·손잡이·제스처를 사용합니다. 앱 보관함과 알림은 각각 실제 컴포넌트에 격리된 앱 목록·알림 데이터를 공급합니다.

![가상 Qt 화면의 앱 보관함과 작업 메뉴](art/Tablet-Apps-Menu.png)

[800×1280 세로 화면](art/Tablet-Apps-Portrait.png)도 렌더링해 한글·앱 메뉴·48px 옵션 버튼·분류·최근 앱 배치를 확인했습니다. 이 두 이미지는 샘플 앱 목록을 사용하는 실제 QML 렌더이며, 물리 기기나 현재 사용자의 실행 중 앱을 촬영한 것은 아닙니다.

별도 CI 작업은 `PySide6-Essentials==6.12.1`을 설치하고 `tests/shell_components.py --require-runtime`을 실행합니다. 런타임이나 실제 테스트 결과가 없으면 실패합니다. [조작 안내와 실기기 확인 항목](docs/TABLET-GESTURES.ko.md)

## 네이티브 화면

12월 1일 밤부터 2일 새벽까지 KDE Plasma·KWin 6.8.3, Qt 6.12.1, KSvg 6.32에서 가상 출력을 검사했습니다. 각 Wayland 세션에는 전용 KWin, 별도 HOME·XDG·D-Bus, 짧은 런타임 경로를 사용했습니다.

| 실제 렌더 | 확인한 내용 |
| --- | --- |
| [가로 1600×1000](art/Native-Landscape.png) | 상태 패널 위·오른쪽 여백 각각 16px. 독 아래 여백 16px, 중심 x=800 |
| [세로 1000×1600](art/Native-Portrait.png) | 같은 세 여백 16px. 독 중심 x=500, 세로용 딸기우유 벽지 |
| [KSvg 표면과 버튼](art/Native-Frames.png) | 네 팔레트의 패널·대화상자·툴팁·위젯. 아래로 길어지는 그림자와 기본·호버·누름·포커스 상태 |
| [Aurorae 창](art/Aurorae-Native.png) | 실제 관리되는 Qt 창의 일반·최대화 화면. 딸기우유 제목 색 `#FFF0F0`, 복원 후 원래 위치와 크기 |

가로·세로 모두 위쪽 상태 표시줄 본체는 **205×32 논리 픽셀**, 독은 **450×72 논리 픽셀**로 측정됐습니다. 트레이와 시계의 세로 영역은 24픽셀, 둘 사이 간격은 4픽셀이며 중심선은 y=32입니다. 트레이 아이콘에는 Plasma의 작은 간격을 사용합니다. 상태 표시줄의 위·오른쪽과 독 아래 여백은 각각 16픽셀이었습니다. 세로 화면에서도 독 양옆에 275픽셀이 남았습니다. 두 패널 모두 내용 너비에 맞춰져 있어 시각 표기와 실행 중인 앱에 따라 너비가 달라집니다.

임시 세션에서 이전 템플릿으로 만든 상태 표시줄에 새 템플릿을 실행해 64→32픽셀 변경을 확인했습니다. 위젯 ID, 기존 개인 패널과 아래 독을 보존했습니다. 이후 사용자가 높이를 44픽셀로 바꾼 상황에서 다시 실행해 그 값도 보존했습니다. 32픽셀 상태 표시줄의 내부 버튼은 48픽셀 터치 크기보다 작습니다.

KSvg로 4종 표면의 기본·반투명·단색·불투명 변형을 88×54, 304×68, 380×256에서 렌더링했습니다. 표면의 일반 모서리는 반경 16 논리 픽셀입니다. 패널의 9분할 그림자는 아래로 퍼지며 위쪽은 투명하게 처리합니다. 기본 버튼은 실제 Plasma Components에서 56×51로 배치됐고, 왼쪽 가장자리 안쪽 1픽셀의 합성 터치, 호버, 누름, Tab 포커스, 움직임 줄이기에서 0ms 전환을 확인했습니다. 기본 버튼의 키보드 포커스는 팔레트별 강조색을 사용합니다. 원형 버튼·스위치 손잡이·슬라이더 손잡이는 48픽셀 영역 안에 지름 32의 정원을 그립니다. 실제 컴포넌트 렌더에서 안티앨리어싱을 제외한 단색 영역도 모두 30×30이었습니다.

Aurorae는 4팔레트 × 낮·밤 2종 × 11버튼 × 8상태, 총 704개를 48×48로 렌더링했습니다. KDecoration3에서 네 팔레트의 활성·비활성 제목 색 8종과 최대화 시 그림자 해제, 복원 시 그림자 복귀를 확인했습니다. [창 장식 색과 치수](docs/legacy-plasma/WINDOW-DECORATION.ko.md)

연속 곡률 변경 후 KSvg에서 192개 모서리의 49,152픽셀을 대조했습니다. 본체·마스크·그림자 합성의 알파 오차는 0이었고, 흰색과 검은색 배경에서 그림자의 코너 타일과 직선 타일 사이 최대 RGB 차이는 채널당 1/255였습니다. 4배 렌더에서 모서리의 가로·세로 가장자리로부터 같은 거리의 대각선을 따라 마스크가 절반 이상 채워지는 첫 픽셀 중심은 2.625 논리 픽셀이었습니다.

Aurorae의 네 모서리에 대해 실제 프레임·흐림 영역과 기준 곡선을 비교했습니다. 경계에서 0.8픽셀 이상 떨어진 곳은 모두 일치했고, KDecoration3의 1비트 마스크는 반투명 경계에서 본체 알파 50% 기준보다 네 모서리 합계 28픽셀을 더 포함했습니다. 일반 Qt 창은 보통 경계 설정에서 네 모서리에 곡선이 나타났습니다. 창 경계를 없앤 Qt 창은 아래 두 꼭짓점이 앱 본문 색으로 채워졌고, 자체 헤더를 쓰는 GTK 창은 창과 본문의 위치·크기가 430×180으로 일치했습니다. [창 모서리 실측 이미지](art/Aurorae-Corners.png)

네 개의 밤 전역 테마에서 색상 스킴과 같은 색의 창 장식을 연결했습니다. 각각의 실제 KWin 일반·최대화 창에서 활성 제목색이 공통 원본의 카드색과 일치하고, 복원하면 원래 크기로 돌아왔습니다. 야간 팔레트의 활성·비활성 제목 대비는 최저 8.37:1, 최소화·닫기 버튼의 실제 기본·호버·누름 대비는 최저 5.99:1이었습니다. [밤 창 실렌더](art/Aurorae-Night.png) · [밤 셸 표면과 버튼](art/Native-Dark.png) · [야간 팔레트](source/dark-palettes.json)

그림자는 공통 원본에서 기본·패널·누름 불투명도를 각각 0.09·0.105·0.06으로 조정했습니다. KDecoration3에서 8종 일반 창의 윗변과 두 모서리 위 640×5픽셀의 최대 그림자 알파가 0이었습니다. 아래 중앙은 활성 낮 35/255, 활성 밤 57/255였습니다. 원형 창 버튼은 위 0, 아래 기본 21/255, 누름 12/255였습니다. Qt SVG로 확인한 스위치·슬라이더·원형 액션 버튼도 위 0, 아래 21/255였습니다.

KSvg 프레임에서는 윗변 위 최대 알파가 0이었습니다. 아랫변 그림자의 최고 알파는 패널·독 48→36, 대화상자 54→41, 툴팁 35→26, 위젯 43→32, 버튼 13→10으로 감소했습니다. 각 수치는 이전 배포본과 같은 위치에서 측정한 0~255 값입니다.

제어 센터에서 사용하는 Qt Quick 그림자를 같은 크기의 투명 캔버스에 그려 두 버전을 비교했습니다. 패널의 위/아래 알파는 12/32에서 0/22, 일반 컨트롤은 8/28에서 0/20, 눌림은 2/16에서 0/11로 줄었습니다. 수치는 0~255 기준이며, 위 수치는 표면 위 전체, 아래 수치는 아랫변 중앙 단면의 최대값입니다.

실제 태블릿의 손가락 터치·화면 배율별 정확도·센서 회전·가상 키보드는 기기에서 확인할 항목입니다. 이번 가로·세로 캡처는 각각 독립적으로 시작한 세션입니다.

## 설치·제거와 패키지

- `python3 tests/verify.py`로 파일 구조, 팔레트, 원본 SVG 및 설치·제거를 재검사할 수 있습니다. Python 표준 라이브러리만 사용합니다.
- 임시 데이터 폴더가 없는 상태에서 기본 실행은 아무것도 쓰지 않았습니다. 설치를 두 번 실행해도 파일이 중복되지 않았습니다. 파일 수정, 패키지 안에 개인 파일 추가, 기존 이름 충돌, 끊어진 심볼릭 링크에서 관리 도구가 중단했습니다. 원본을 복구한 후에는 제거가 완료됐습니다.
- 낮·밤 색상 스킴 8종의 각 8개 색상 그룹에서 기본 배경색과 본문·보조·링크·강조·상태 텍스트 8개를 비교했습니다. 총 512쌍이 4.5:1 이상이고, 밤 스킴의 최저 대비는 5.25:1입니다. 반투명 표면과 개별 앱이 별도로 조합하는 색은 배경에 따라 달라질 수 있습니다.
- KPackage 도구에서 전역 테마와 패널 템플릿을 검색했고, 설치 폴더의 모든 SVG와 JSON을 파싱했습니다. Aurorae 창 장식의 렌더와 제약은 [창 장식 기록](docs/legacy-plasma/WINDOW-DECORATION.ko.md)에 담았습니다.

디자인 모아보기의 아이콘은 시안용 그림입니다. 이 문서의 네이티브 가로·세로 화면은 시험 세션에 실제로 설치된 아이콘과 앱을 보여줍니다.

## 셸과 앱

- [터치 셸](companion-shell/README.ko.md)에서는 실앱 실행, 창 전환, 같은 세션에서의 화면 회전, 글꼴·재질·움직임 설정 보존과 하드웨어 가속 흐림 효과의 픽셀 차이를 점검했습니다.
- [두 창 배치](companion-shell/pairing/INTEGRATION.md)는 짝수·홀수 가로세로 출력에서 1:1·2:1·1:2 배치, 자리 교환, 원래 프레임 복원과 배치 불가 창에 대한 안내를 시험했습니다.
- [Qt 앱](apps/README.ko.md), [GTK 3 앱](apps/gtk3/README.ko.md), [브라우저](apps/browser/README.ko.md)의 결과와 엔진별 제약은 각 기록에 있습니다.
- Marshmallow Paper의 KDE·시스템 아이콘 이름 40개를 16·24·32·48px로 렌더한 결과 160건이 배포 SVG와 일치했습니다. Firefox, NAVER Whale, GNOME 텍스트 편집기·계산기는 앱 보관함과 열린 창에서 각 앱이 설치한 원본 파일을 선택했습니다. [아이콘 검수](art/Icons.png)
- 서체와 문구는 실제 렌더와 agy의 Gemini 4 Neon High 검수를 거쳤습니다. [서체와 문구](docs/design/UX-WRITING.ko.md)

터치 셸의 모든 시트가 실제로 만들어지는지는 `python3 tests/shell_smoke.py`로 확인합니다. 독립된 가상 KWin 세션에서 제어 센터, 달력, 모양과 움직임, 앱 보관함, 열린 창, 알림을 차례로 열고 셸에 시트가 준비됐는지 묻습니다. 사용 중인 세션과 설정은 건드리지 않습니다.

셸 부품의 조작은 `python3 tests/shell_components.py`로 확인합니다. 구간 선택, 스위치 줄, 조절 줄, 음량·밝기 막대, 버튼, 마시멜로, 아일랜드를 화면 없이 띄워 실제 포인터 이벤트로 누르고 끕니다. 막대가 탭으로는 움직이지 않고 끈 거리만큼만 움직이는지, 아일랜드가 타이머에 맞춰 나타나고 펼쳐졌다 사라지는지를 포함합니다. 셸 런타임은 `tests/qml/stubs`의 대역으로 바꿔 끼웁니다.


## 커스터마이징·위젯·아일랜드 확장 (2026-12-02)

이번 확장은 Linux의 **Qt/PySide6 6.12.1, offscreen, software 렌더러**에서 검사했습니다. 앞 절의 기존 네이티브 Plasma 검증과는 별개의 검사입니다. 이번 환경에는 `qs`와 KWin이 없어 `tests/shell_smoke.py`는 건너뛰었습니다.

2차 확장까지의 결과는 Qt Quick Test **122 passed / 0 failed / 0 skipped**, Node 스키마 **106 assertions**, 패키지 검사 **15건**, 시스템 리소스 검사 **2건** 통과입니다. 임시 사용자 경로에서 터치 셸을 설치해 추가된 색상·달력·할 일·미디어 런타임 파일 8개가 원본과 일치하는지 확인한 뒤 제거도 완료했습니다.

- Node 설정 검사: 이전 형식 이전, 종류·범위 검증, 프리셋의 개인 데이터 제외, 야간 구간, 가져오기·내보내기.
- Qt Quick Test: 실제 설정 화면·위젯·아일랜드·제어 센터의 마우스·키보드·합성 터치 조작. 작은 폭·높이에서 아래쪽 조작에 스크롤로 접근.
- 지연 저장 검사: 빠른 연속 선택과 원래 값으로 되돌리기, 쓰기 실패 후 재시도, 집중 시작 직후 취소와 방해 금지 복원. 실제 Config와 TimerState에 완료 시점을 제어하는 FileView 대역을 사용. 할 일을 저장할 때 모델이 잠깐 이전 상태로 돌아가 키보드 초점을 잃던 문제도 재현·수정.
- 미디어 검사: 재생·일시 정지 상태 유지, 플레이어 전환, 지원되지 않는 조작 차단. 마우스·합성 터치·키보드로 위치 탐색, 긴 터치 중 아일랜드 유지, 곡·플레이어 변경과 닫기 시 드래그 취소, 표지 URL 정책을 포함. MPRIS 대역을 사용.
- 강조색 검사: 8개 밝고 어두운 팔레트와 9개 극단적인 입력색의 불투명 표면 대비, 실제 입력·미리보기·저장 실패, 모서리의 빠른 되돌리기. 300px 내용 폭에서도 주요 터치 영역을 유지.
- 달력·할 일 검사: 윤년·월/연도 경계, 시작 요일, 48px 날짜 버튼과 가로 스크롤, 키보드 탐색. 여러 화면의 연속 편집 병합, 100개/160자 제한, 읽기 전용 상태, 저장 성공 전 입력 보존과 실패 후 재시도, 프리셋에서 개인 데이터 보존.
- 설치·제거와 생성물: `tests/verify.py`, `tests/test_system_surfaces.py`, `source/build_design.py --check`, `git diff --check` 통과.

새 설정은 900px·390px 폭에서, 위젯은 300px 폭·260px 높이에서, 펼친 아일랜드는 260px 폭과 360px 높이에서 검사했습니다. 주요 새 버튼은 48px이며 기존 최대화 상단바 안의 축약 아일랜드는 32px 예외를 유지합니다. [새 부품 렌더와 사용법](docs/PERSONALIZATION.ko.md)

실제 Wayland의 레이어 배치·키보드 포커스 전달·다중 출력·F11 전환·실제 MPRIS/충전/음량 이벤트·물리 터치는 이번 검사에 포함하지 않았습니다. CI의 별도 `shell-components` 작업은 Qt 런타임을 설치하고 부품 검사가 조용히 생략되지 않도록 `--require-runtime`으로 실행합니다.

## PR #4의 앱 실험실·날씨 기록 (2026-12-02)

아래 두 절은 [PR #4](https://github.com/choru06/Marshmallow/pull/4)의 `67f0773`까지에서 보고한 **과거 검증 기록**입니다. 통합 후보에서 다시 실행한 결과가 아니며, 당시 설정 스키마는 버전 4였습니다. 통합본은 스키마 5를 사용합니다.

### 앱 실험실·날씨·움직이는 배경 확장 (2026-12-02)

3차 확장 후 같은 Qt 6.12.1 offscreen/software 환경에서 **18개 Qt suite, 183 passed / 0 failed / 0 skipped, QML 경고 0**을 확인했습니다. Node 설정 검사는 **129 assertions**입니다. Python 검사는 아이콘 생성 20건, 테마 어댑터 12건, 실험실 저장·요청 18건, 설치된 실험실 통합 1건, 배경 패키지 3건, 기존 설치 패키지 15건, 시스템 리소스 2건입니다.

- **아이콘 생성**: 로컬 SVG·SVGZ·PNG 읽기와 세 가지 스타일의 실제 QtSvg 픽셀, 원본 보존, 크기·압축 해제·참조 확장 제한, 외부 참조·실행 요소 거부. 실제 설치된 Inkscape·Blender 등의 원본도 로컬에서 렌더했습니다.
- **앱 실험실**: 원자적 저장 실패, 미래 버전 보존, 경로 링크 우회 차단, 앱에 묶인 미리보기 토큰, 적용 아이콘 수거, 저장과 실행 분리, 대소문자가 다른 앱 ID의 독립 라우팅, 요청 시간 초과 뒤 늦은 stdout·종료 신호 격리. Qt/GTK 테마는 표준 컨트롤과 실행 인수·환경을 검사했으며 임의의 설치 앱을 실제로 실행하지 않았습니다.
- **설치된 실행 경로**: 격리한 HOME/XDG에 실제 설치한 뒤 원본 앱·SVG fixture로 CLI를 호출하고 테스트 전용 실행파일이 받은 인수·환경·작업 폴더·생성 QSS를 검사했습니다. 설치 복사본의 CLI를 `-B` 없이 실행해도 번들에 Python 캐시가 생기지 않았고, 설치된 제거 도구로 영수증 검사를 거쳐 제거했습니다. 개인 설정·적용 아이콘·원본 fixture는 유지됐습니다.
- **날씨 데이터**: 명시적 지역 선택·저장 전 요청 방지, 30분 갱신·15초 제한, 지역 변경 시 이전 응답 무시, 실패 시 같은 지역의 이전 값 유지, 자료 나이·단위·현재 공식 WMO 코드 검증. 실시간 HTTP 요청으로 Open-Meteo 응답 필드·단위도 별도로 확인했습니다. 자동 테스트는 재현 가능한 주입 응답을 사용합니다.
- **장면과 배경 설정**: 비·물결, 눈 누적·녹음, 맑음·구름·안개·뇌우, 낮·밤 12가지 렌더, 최대 64개 강수 입자·34ms 갱신, 숨김·비활성·움직임 줄이기 정지. 실제 WallpaperView·설정 UI와 GIF를 Qt에서 검사했고, 360×360 화면에서 키보드 스크롤과 48px 조작을 확인했습니다. 네 팔레트에서 밝거나 어두운 시계 글자용 보정과 보정 해제를 검사했습니다.
- **동영상**: CI의 결정적 검사는 실제 VideoWallpaper에 Qt Multimedia 상태 대역을 연결해 로컬 파일 제한·지연 로드·무음·반복·정지를 검사합니다. 별도로 이 환경의 실제 Qt Multimedia에서 생성한 로컬 VP9 WebM의 재생·반복·정지를 확인했습니다. 이때 QML 경고는 없었고 가상 환경의 PulseAudio 연결 경고가 있었습니다. 다른 코덱과 GPU 조합은 검증하지 않았습니다.

새 캡처 [앱 실험실](art/App-Lab.png), [날씨 설정](art/Weather-Settings.png), [날씨 장면](art/Weather-Scenes.png)은 **실제 Qt offscreen 부품 렌더**이며 네이티브 Plasma 캡처가 아닙니다. 날씨 값은 예시 자료입니다. 이 환경에는 Quickshell·KWin·Kirigami 잠금화면 호스트가 없으므로 실제 Wayland 배치·KCM 적용·기기 잠금화면·장시간 GPU/배터리 부하는 대상 기기에서 확인해야 합니다.

### 테마 공방·앱 실험실 통합과 코드 리뷰 (2026-12-02)

PR #2의 `9ddf5fb`에 있는 앱 실험실·날씨·배경을 테마 공방 확장에 통합했습니다. 당시 PR에서 보고한 테마 공방 단계의 204건과 위의 183건은 각각 통합 전 변경의 기록이며, PR #4의 최종 결과는 **20개 Qt suite, 279 passed / 0 failed / 0 skipped, QML 경고 0**입니다. Qt 집계는 초기화·정리를 포함하며, 같은 Qt/PySide6 6.12.1 offscreen/software 환경을 사용했습니다. Node 설정 스키마는 **287 assertions**, 테마·조합·왕복·색 대비는 **20,221 assertions**를 통과했습니다.

기존 앱 실험실을 리뷰해 SVG 뷰포트 밖 도형의 침범, CSS 수치 제한 우회, 캐시의 SVG 검증 누락, FIFO 입력의 무한 대기, 깊은 JSON 오류 응답, 오래된 미리보기 적용, 비정상 종료·시간 초과 처리, 비정상 응답과 앱 선택 경합을 수정했습니다. Qt 표준 컨트롤에서는 큰 반경의 버튼, 숫자 입력기 화살표, 낮은 대비의 키보드 초점을 실제 픽셀·입력 이벤트로 검사했습니다.

Python 회귀 검사는 아이콘 **26건**, 테마 **14건**, 저장·요청 **27건**, 설치된 앱 실험실 **1건**, 기존 패키지 **15건**, 시스템 표면 **2건**, 배경 패키지 **3건**을 통과했습니다. 전체 Qt 집계 중 앱 실험실 화면·전송·셸 연동은 **41 passed**입니다. GTK 3.24.49 생성 CSS 8가지 조합은 파싱 경고 0으로 확인했으며 네이티브 GTK 화면 검증은 포함하지 않습니다. 디자인 생성물 검사도 통과했습니다.

실제 설치 앱을 임의로 실행하지 않았으며, 저장·실행 실패와 프로세스 신호는 격리한 데이터와 테스트 대역을 사용했습니다. 현재 환경의 Quickshell·KWin 부재와 실제 기기 확인 항목은 앞선 범위와 같습니다. [재현한 문제·수정 근거·명령](docs/archive/APP-LAB-REVIEW.ko.md) · [앱 실험실 사용법](docs/APP-LAB.ko.md)

## PR #10 후속 런타임 검증 (2026-12-03)

설정 복구의 원자성, 화면 출력 전환, 장식 렌더링 비용, 장시간 연결 복구 및 설치 환경 호환성을 보강했다. 아래 명령은 회귀 검증용이며, 실제 하드웨어에서 측정한 결과를 의미하지 않는다.

```sh
python3 tests/test_settings_rescue.py
python3 tests/test_bridge_process.py --require-runtime
python3 tests/test_screen_actions.py
python3 tests/test_security.py
python3 tests/test_touch_update.py
python3 tests/shell_components.py --require-runtime --suite settings --suite window_state --suite widgets --suite material_paint --suite glyph_cache --suite island
```

실제 Plasma Wayland 장비의 출시 전 확인 항목 (미검증):

- 테스트 전용 HOME/XDG 또는 가상 머신에서 설정 저장 중 프로세스 종료 및 손상 복구 후 기존 설정/백업 보존 확인.
- 외부 모니터 연결·해제, 주 화면 교체, 세로/가로 회전 및 서로 다른 배율에서 위젯과 아일랜드 위치/입력 확인.
- 애니메이션 활성·비활성 및 동작 줄이기에서 동일한 화면의 유휴 CPU/GPU 사용률, 프레임 시간, RSS를 비교하고 8시간 이상 반복 실행에서 증가 추세 확인.
- 테스트 세션의 KWin 재시작 및 도우미 종료 후 재연결과 요청 복구, 남은 자식 프로세스 확인.
- Fedora KDE, Arch KDE, Kubuntu의 지원되는 Plasma 6 환경에서 `sh companion-shell/start.sh --doctor` 실행 후 설치·업데이트·제거 검증. 안전한 Linux 원자 이동/프로세스 핸들을 지원하지 않는 환경에서는 무리한 대체 작업 없이 오류나 수동 종료 안내가 표시되어야 한다.

실제 장비가 필요한 검증은 CI의 offscreen/software 및 테스트 대역 결과와 구분하여 기록한다.
