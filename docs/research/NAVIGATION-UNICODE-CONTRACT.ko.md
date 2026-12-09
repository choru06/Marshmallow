# 탐색 Unicode 입력 계약 통합

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. Rust [str::split_whitespace](https://doc.rust-lang.org/std/primitive.str.html#method.split_whitespace), [char::is_control](https://doc.rust-lang.org/std/primitive.char.html#method.is_control), Qt [QString](https://doc.qt.io/qt-6/qstring.html) 및 [TextInput](https://doc.qt.io/qt-6/qml-qtquick-textinput.html). 기존 #1414는 클릭 의도, #1415는 compositor 검색 정렬; 이 변경은 입력/argv/응답 일치 계약입니다.

JS trim/\\s는 FEFF를 공백으로 보지만 Rust는 그렇지 않습니다. 고립 surrogate는 UTF-8에서 원래 값을 잃고, 128 UTF-16 단위는 128 Unicode scalar와 다릅니다. WindowSearchLogic의 scalar 검사와 Unicode White_Space 토큰 분리를 3개 탐색 표면에 공유하고 raw query를 요청/응답 비교에 유지합니다. 필드는 최대 256 UTF-16 단위, 실제 CLI는 기존 128 scalar/8 token 제한. 기존 진입 openQuery의 128 scalar 절단 계약 및 IME gate 유지. 로컬 ranking 알고리즘 자체는 변경하지 않습니다. 새로운 파일/런타임 의존성 없음(문서 제외).

원 PR #1434의 검증 기록: V8 실제 JS 함수 전후 150 검사에서 불일치 12→0. 기존 3개 Node 테스트 본문을 V8 assertion/loader 대역에서 실행해 13 테스트, 169 assertion 통과. 이 수치는 당시 작성자의 기록이며 아래 통합 검증과 구분합니다.

2026-12-09 통합 기준 HEAD는 `330694289af8c172f0f54fce27534af7a683b684`입니다. #1410(Overview 요청 작업 공간·clamped page), #1414(누른 시점의 탐색 의도), #1434(Unicode 계약), #1435(창 검색의 작업·목적지 의도), #1463(드래그 접촉 소유권)의 merge-base는 모두 위 `a71d92b0`이며 담당 파일의 HEAD 내용도 그 기준과 같았습니다. 각 PR의 `git diff <base>..<branch>`를 비교해 함께 적용했습니다. `start.sh`의 `NavigationIntentButton.qml` 설치 의존성은 상위 통합 작업자가 별도로 반영했습니다.

WSL Marshmallow에서 실제 `node --test tests/test_desktop_navigator_logic.js tests/test_desktop_palette_logic.js tests/test_navigation_intent.js tests/test_window_search_logic.js tests/test_workspace_overview_logic.js`로 **20/20 통과**했습니다. `/home/dev/.venvs/marshmallow/bin/python -B tests/shell_components.py --require-runtime --suite desktop_navigator --suite desktop_palette --suite window_search --suite workspace_overview`는 Qt 6.12.1 offscreen·software 및 기존 서비스 대역으로 **4/4 스위트, 45/45 항목 통과, QML 경고 0**입니다(초기화·정리 항목 포함). 세 검색 필드의 실제 `insert()` 경로로 FEFF를 포함한 원문과 128개 astral 문자가 필드·요청 argv에 유지되는지 추가 검증했습니다. 기존 진입 의도, 늦은 응답, 키보드 취소, 가로·세로 48px 터치 영역 및 움직임 줄이기 검사도 유지했습니다.

기존 `check.yml`의 `tests/test_*.js` glob과 전체 QML 검색에 포함되므로 필수 워크플로 추가는 없습니다. 전용 `everyday-tools.yml`에서도 새 의도 검사를 직접 실행하려면 기존 Node 명령에 `tests/test_navigation_intent.js`를 추가할 수 있습니다. 워크플로는 이 작업에서 수정하지 않았습니다. Python 파일 변경은 없으며 기존 Python 3.9 grammar 검사도 통과했습니다. 공유 작업 트리의 전체 Node·CI 범위 검사에는 다른 동시 작업의 실패가 있어 최종 통합 검증은 상위 작업자가 수행합니다. 실제 IME, 클립보드 붙여넣기, 가상 Wayland·실기기, Rust 검사는 이 작업에서 실행하지 않았습니다.
