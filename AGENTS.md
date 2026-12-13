# Marshmallow 작업 지침

## 공통 원칙

- 사용자에게는 한국어 존댓말로 답합니다. 모르는 사실은 확인하고, 실행한 검사와 확인하지 못한 범위를 구분합니다.
- 작업 전 `git status --short`를 확인하고 기존 사용자 변경을 보존합니다. 스킬의 초기화·삭제·재작성 예시는 기존 작업을 버릴 권한을 주지 않습니다.
- 사용자의 요청과 이 프로젝트의 구체적인 기준을 외부 스킬의 일반적인 권장사항보다 우선합니다. 이미 허용된 작업과 통상적인 가역적 수정은 불필요하게 재확인하지 않습니다.

## 프로젝트 스킬

스킬 원본은 `.agents/skills/`에 있습니다. Claude Code의 `.claude/skills/`와 구버전 Antigravity의 `.agent/skills/`는 같은 디렉터리를 가리키는 개별 상대 심볼릭 링크입니다. 스킬은 작업과 관련될 때만 읽습니다.

| 작업 | 사용할 스킬 |
| --- | --- |
| QML 작성·수정·바인딩 문제 | `qt-qml` |
| Qt Quick 회귀·입력·신호 테스트 | `qt-qml-test` |
| 화면·레이아웃·접근성 검토 | `qt-ui-design` |
| QML 코드 검토(커밋 전 린트·심층 분석) | `qt-qml-review` |
| QML 지연·렌더링·메모리 분석 | `qt-qml-profiler` |
| 모션 원칙(스프링·중단·재질·움직임 줄이기) | `apple-design` |
| 모션 감사·개선 계획 / 모션 변경 검토 | `improve-animations` / `review-animations` |
| 상투적인 AI풍 화면 점검·다듬기(HIG 우선, 디저트 재질·모션 유지) | `unslop` |
| Rust 데몬 작성·검토 | `rust-best-practices` |
| 버그·테스트 실패 원인 조사 | `systematic-debugging` |
| 동작 변경의 재현 테스트와 구현 | `test-driven-development` |
| 완료·수정·통과 여부 보고 | `verification-before-completion` |

선정 근거, 버전, 사용 예시는 `.agents/README.ko.md`, 출처와 파일 해시는 `.agents/skills.lock.json`에 있습니다. 스킬의 `Bash`, `Read`, `$ARGUMENTS` 같은 표기는 현재 도구의 동등한 기능과 사용자 요청으로 해석하며 특정 제품의 전용 도구를 전제하지 않습니다.

## 프로젝트에 적용할 기준

- Linux, Wayland, Quickshell과 Qt 6 QML의 **독립 세션**(`companion-shell/standalone/`, Rust 데몬)을 기준으로 작업합니다. 이 저장소를 일반적인 웹 앱이나 CMake 기반 앱으로 전환하지 않습니다.
- KDE Plasma 6 지원은 곧 제거할 예정입니다. 새 기능은 독립 세션 경로(`StandaloneWindowMonitor.qml`, `StandaloneLogic.js`, 데몬 백엔드)에서 먼저 구현하고 검증합니다. Plasma 전용 경로(`window-state/`, KWin 스크립트)를 새로 만들지 않으며, 기존 Plasma 코드는 제거를 요청받기 전까지 동작을 유지합니다.
- UI는 `docs/DESIGN.ko.md`, `source/design.json` 및 기존 QML 토큰·컴포넌트를 재사용합니다. 한글 가독성, 가로·세로 화면, 최소 48×48 논리 px의 주요 터치 영역, 키보드 포커스, 움직임 줄이기를 확인합니다.
- 디저트 재질과 말랑한 모션은 제품의 의도입니다. 범용 디자인 지침만을 이유로 제거하거나 새로운 서체·토큰 체계로 대체하지 않습니다. 성능 개선은 측정으로 판단합니다.
- QML 테스트 위치는 `tests/qml/tst_*.qml`입니다. 기존 Quickshell 대역과 `tests/shell_components.py` 실행기를 재사용합니다. 다른 테스트 프레임워크나 CMake 설정을 추가하기 전에 기존 구성을 확인합니다.
- Rust의 MSRV는 `companion-shell/standalone/rust/Cargo.toml`의 `rust-version`을 따릅니다. 최신 예제를 그대로 적용해 지원 버전을 올리지 않습니다.
- Rust 데몬 테스트에서 실행할 스크립트는 `fs::write`와 `set_permissions`로 만들지 않고 `src/test_support.rs`의 `write_script`로 만듭니다(통합 테스트는 `#[path = "../src/test_support.rs"] mod support;`). 테스트 스레드가 쓰기용으로 연 파일을 다른 테스트의 `fork`가 물려받으면 실행이 `ETXTBSY`로 간헐적으로 실패합니다.
- 외부 스킬의 npm 명령은 예시입니다. 실제 검사는 `CONTRIBUTING.md`와 해당 `.github/workflows/`의 명령을 사용합니다. 문서·스킬 설정만 바꾸는 작업은 구조·링크·해시 검증으로 확인하고 불필요한 제품 테스트를 만들지 않습니다.

## 검증

- 스킬 구성: `python3 -B .agents/verify_skills.py`
- QML: `python3 -B tests/shell_components.py --require-runtime` (개발 중 `--suite 이름`으로 축소 가능)
- 순수 JavaScript: `node --test tests/test_*.js`
- Rust: `cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml`
- Python·설치 관련 검사는 `CONTRIBUTING.md`와 변경 대상의 CI를 확인합니다.

Qt offscreen·대역 기반 검사, 가상 Wayland 세션(중첩 Hyprland 등 독립 세션 컴포지터), 실기기 결과를 구분합니다. 런타임이 없어 실행하지 못한 검사를 통과로 보고하지 않습니다.
