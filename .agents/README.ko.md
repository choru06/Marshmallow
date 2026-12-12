# 프로젝트 공용 에이전트 스킬

Marshmallow의 Qt/QML 셸과 Rust 데몬 개발에 맞춘 스킬 13개입니다. **2026-12-05 KST**(디자인·모션 스킬 4개는 **2026-12-10 KST**, `unslop`은 **2026-12-11 KST**)에 공개 원본과 기본 브랜치의 현재 커밋을 확인하고, 움직이는 `main` 대신 확인한 커밋에 고정해 저장했습니다. 개인 전역 설정에 설치하지 않으므로 저장소를 복제한 개발자가 같은 파일을 사용할 수 있습니다.

## 구성과 선정 이유

| 스킬 | 원본 | 용도 | 해당 스킬의 최근 변경일 (UTC) |
| --- | --- | --- | --- |
| [qt-qml](skills/qt-qml/SKILL.md) | Qt 공식 | QML 바인딩, 컴포넌트 수명, 접근성, 렌더링 | 2026-11-02 |
| [qt-qml-test](skills/qt-qml-test/SKILL.md) | Qt 공식 | Qt Quick Test, 포인터·키보드 입력, 신호와 비동기 검사 | 2026-10-01 |
| [qt-ui-design](skills/qt-ui-design/SKILL.md) | Qt 공식 | Qt 화면 설계와 접근성·다중 입력 검토 | 2026-10-01 |
| [qt-qml-profiler](skills/qt-qml-profiler/SKILL.md) | Qt 공식 | `.qtd` 트레이스 분석, 프레임 지연과 메모리 진단 | 2026-10-01 |
| [qt-qml-review](skills/qt-qml-review/SKILL.md) | Qt 공식 | 규칙 기반 QML 린트(48개 이상)와 바인딩·레이아웃·성능 심층 검토, 읽기 전용 | 2026-10-16 |
| [systematic-debugging](skills/systematic-debugging/SKILL.md) | Superpowers | 재현 → 원인 추적 → 가설 검증 → 수정 | 2026-11-03 |
| [test-driven-development](skills/test-driven-development/SKILL.md) | Superpowers | 동작 변경을 재현하는 테스트부터 구현 | 2026-09-19 |
| [verification-before-completion](skills/verification-before-completion/SKILL.md) | Superpowers | 실행 결과를 근거로 완료·통과 여부 보고 | 2026-07-24 |
| [rust-best-practices](skills/rust-best-practices/SKILL.md) | Apollo GraphQL 공식 | 소유권, 오류 처리, Clippy, 성능과 Rust 코드 검토 | 2026-09-28 |
| [apple-design](skills/apple-design/SKILL.md) | Emil Kowalski | 스프링·중단 가능한 전환, 재질과 깊이, 움직임 줄이기 원칙 | 2026-12-09 |
| [improve-animations](skills/improve-animations/SKILL.md) | Emil Kowalski | 모션 코드 감사와 실행 계획 작성, 소스 수정 없음 | 2026-12-09 |
| [review-animations](skills/review-animations/SKILL.md) | Emil Kowalski | 모션 변경 검토, 직접 호출할 때만 실행 | 2026-11-13 |
| [unslop](skills/unslop/SKILL.md) | Damir Sokolovsky | 상투적인 AI풍 화면 점검과 다듬기, 한국어 조판 참고(`references/cjk.md`) | 2026-12-04 |

기술 적합성, 원 제작자, 공개 라이선스, 유지보수 상태와 공개 인기도를 함께 보았습니다. 웹 전용 프레임워크·배포 스킬은 이 프로젝트의 주요 구성과 맞지 않아 포함하지 않았습니다. `unslop`은 웹 기준이지만 화면 점검 목록으로 쓰기 위해 추가했습니다.

별점형 사용자 평점이나 스킬별 성능 평가를 확인한 것은 아닙니다. 아래 스타 수는 **원본 저장소 전체의 관심도**이며 개별 스킬의 품질 보증이나 설치 수가 아닙니다. Qt와 Apollo는 인기도보다 해당 기술의 공식 제작자라는 점을 우선했습니다.

| 원본 저장소 | 확인 시 GitHub 스타 | 저장소 최근 push (UTC) | 고정한 기본 브랜치 커밋 |
| --- | ---: | --- | --- |
| [TheQtCompanyRnD/agent-skills](https://github.com/TheQtCompanyRnD/agent-skills) | 585 | 2026-12-01 | `6b14b705c2cd` |
| [obra/superpowers](https://github.com/obra/superpowers) | 332,939 | 2026-11-28 | `22f0b463e7a5` |
| [apollographql/skills](https://github.com/apollographql/skills) | 139 | 2026-12-03 | `02e1fc572a83` |
| [emilkowalski/skills](https://github.com/emilkowalski/skills) | 64,206 | 2026-12-09 | `5feb47473c2b` |
| [heydamir/unslop](https://github.com/heydamir/unslop) | 28,889 | 2026-12-10 | `3e8d27c9469e` |

저장소 push 일자와 스킬 자체의 변경일은 다릅니다. 최신 기본 브랜치에서 가져왔더라도 모든 스킬이 최근에 수정된 것은 아닙니다. 전체 커밋 SHA와 스킬별 최근 변경 커밋은 [skills.lock.json](skills.lock.json)에 기록했습니다.

## Codex · Claude Code · Antigravity

| 도구 | 읽는 위치 | 구성 |
| --- | --- | --- |
| Codex | `.agents/skills/<이름>/SKILL.md` | 실제 파일 |
| Claude Code | `.claude/skills/<이름>/SKILL.md` | 각 스킬을 공용 원본으로 연결 |
| 최신 Antigravity | `.agents/skills/<이름>/SKILL.md` | 실제 파일 |
| 구버전 Antigravity | `.agent/skills/<이름>/SKILL.md` | 각 스킬을 공용 원본으로 연결 |

프로젝트 공통 기준은 루트 [AGENTS.md](../AGENTS.md)에 있고 [CLAUDE.md](../CLAUDE.md)는 이를 가져옵니다. 스킬 사본을 도구마다 복제하지 않으므로 한쪽만 오래되는 문제를 피할 수 있습니다. Git 복제 시 심볼릭 링크를 보존해야 합니다.

설치 후 **다음 턴부터 사용**할 수 있습니다. 이미 열린 도구에서 목록이 갱신되지 않으면 새 대화나 프로젝트 재열기로 다시 읽게 하세요. 실제 자동 선택과 실행은 사용 중인 도구의 버전·설정·권한·런타임에 따라 달라집니다.

세 도구 모두 자연어로 스킬 이름과 작업을 지정할 수 있습니다.

```text
qt-qml과 qt-ui-design을 사용해서 WeatherWidget.qml의 터치 접근성을 검토해 주세요.

systematic-debugging을 사용해서 이 QML 바인딩 오류를 재현하고 원인을 찾아 주세요.

qt-qml-test를 사용해서 tests/qml/에 회귀 테스트를 추가하고 기존 실행기로 검증해 주세요.

rust-best-practices를 사용해서 companion-shell/standalone/rust/의 오류 처리를 검토해 주세요.
```

Claude Code에서는 `/qt-qml`, `/systematic-debugging`처럼 직접 호출할 수 있고, Codex에서는 `$qt-qml`처럼 이름을 지정할 수 있습니다. Antigravity에서는 작업 설명에 이름을 명시하시면 됩니다.

QML 테스트 실행에는 Qt Quick Test 또는 프로젝트에서 사용하는 PySide6 런타임이 필요합니다. 새 성능 트레이스 수집에는 `qmlprofiler`와 QML 디버깅이 가능한 실행 파일이 필요하며, 기존 `.qtd` 분석은 동봉한 Python 파서로 할 수 있습니다. 스킬 설치가 Qt 도구를 설치하거나 현재 데스크톱 세션을 바꾸지는 않습니다.

공식 경로와 호출 규칙 확인: [Codex 스킬](https://learn.chatgpt.com/docs/build-skills), [Claude Code 스킬·심볼릭 링크](https://code.claude.com/docs/en/skills), [Claude 프로젝트 지침 가져오기](https://code.claude.com/docs/en/memory), [Antigravity 스킬](https://antigravity.google/docs/skills/), [Antigravity 프로젝트 지침](https://antigravity.google/docs/rules/).

## 프로젝트에 맞춘 변경

다운로드한 참고 문서의 내용과 파서는 보존했습니다. 다음 지침은 프로젝트 경로와 도구 호환성에 맞춰 수정했고, 일부 Markdown의 줄 끝 공백과 파일 끝 빈 줄을 정리했습니다. 파일별 원본·설치본 SHA-256을 잠금 파일에서 비교할 수 있습니다.

- `qt-qml-test`: 기본 출력 경로를 `tests/qml/`로 지정하고 기존 `tests/shell_components.py` 실행기로 연결했습니다.
- `qt-qml-profiler`: Qt 경로를 찾을 때 `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`를 모두 참고하도록 했습니다.
- `systematic-debugging`: 플러그인 전용 `superpowers:` 접두사를 제거해 함께 설치된 스킬 이름으로 연결했습니다.
- `test-driven-development`: 기존 사용자 작업을 삭제하지 않도록 재작성 범위를 명확히 하고, 문서·설정 변경은 적절한 직접 검증을 사용하도록 했습니다.
- Emil Kowalski의 모션 스킬 3개는 원본을 그대로 두었습니다. 예시는 CSS·Motion 등 웹 기준이므로 원칙과 수치를 QML의 `Behavior`·`SpringAnimation`·`NumberAnimation`과 프로젝트 모션 토큰(`docs/design/MOTION.ko.md`, `source/design.json`)으로 옮겨 적용하고, 충돌하면 프로젝트 HIG를 따릅니다. `improve-animations`는 계획 파일을 `plans/`에 씁니다.
- Qt 스킬에는 원래 포함된 BSD-3-Clause 고지를 유지했습니다. Superpowers, Apollo, Emil Kowalski 스킬에는 각 원본 저장소의 MIT 고지를 함께 넣었습니다. `unslop`에는 원본 저장소의 CC BY 4.0 전문을 넣었고, 문서 안의 저작자 표시를 유지합니다.
- `unslop`은 원본을 그대로 두었습니다. React·Tailwind·CSS 기준이므로 점검 목록으로 쓰고 QML로 옮겨 적용합니다. 스프링·오버슈트, 유리·아크릴 재질, 높이·너비 모핑, 해요체 마스코트 인사, 프로젝트 서체·토큰을 slop으로 보고 지우지 않으며, 터치 영역은 원본의 32~36px가 아니라 48×48 논리 px를 지킵니다. 충돌하면 프로젝트 HIG를 따릅니다. `scripts/`의 화면 저장·영상 도구는 웹 페이지 전용이고 Playwright·ffmpeg가 필요해 사용하지 않습니다.

스크립트 실행 예시의 npm·CMake 명령은 저장소 구성을 먼저 확인하고 해석해야 합니다. 특히 Superpowers의 `find-polluter.sh`는 npm 프로젝트용 원본 보조 도구라 이 저장소의 기본 테스트 실행기로 사용하지 않습니다. Rust 예제는 프로젝트 MSRV인 1.75와의 호환성을 확인해야 합니다.

## 검증과 갱신

저장소 루트에서 다음 명령으로 파일 해시, 스킬 이름·설명, 라이선스와 두 도구용 링크를 오프라인으로 검사합니다.

```sh
python3 -B .agents/verify_skills.py
```

이 검사는 설치 파일의 일관성을 확인합니다. 세 제품의 실제 세션에서 스킬이 선택·실행되는지까지 검증하는 것은 아닙니다.

업데이트할 때는 [skills.lock.json](skills.lock.json)의 원본 저장소에서 변경 내역과 라이선스를 검토하고, 새 커밋으로 고정해 임시 디렉터리에 먼저 내려받으세요. 위의 프로젝트 적용 사항을 비교한 뒤 파일·해시·변경일을 함께 갱신하고 검증 명령을 실행합니다. 자동으로 원격 `main`을 따라가거나 전역 플러그인·훅을 설치하지 않습니다.
