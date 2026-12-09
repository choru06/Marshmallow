# Sugar IME candidates — 읽은 후보와 보낼 명령의 일치

PR #1433 (`origin/design/sugar-ime-candidates-20261209`, `e4b8099d`)를 공통 merge-base `a71d92b0f9588771014f91f1316386182dcb86b1`부터 비교했다. Wave0–4 통합 HEAD `33069428`의 할당 IME 파일은 이 기준과 같았다.

Fcitx가 소유하는 text context와 layer-shell의 no-keyboard-focus 계약을 유지한다. 같은 table의 caret/cursor 갱신에서는 rows reference를 보존하고, 같은 revision으로 후보·페이지 정책을 바꾸는 갱신은 거부한다. 연결별 session identity와 revision당 로컬 1회 소비로 재연결 전 버튼과 중복 명령을 차단한다. 누르는 동안 provider/session/revision/output/action/index/allowed가 바뀌었다 돌아와도 해당 입력은 폐기한다.

고정 폭 trailing seal은 실제 Fcitx cursor에만 표시한다. 커서는 최소 거리로 보이게 스크롤하고 드래그 중 갱신은 이동 종료까지 보류한다. Qt 6.12에서 delegate 배치보다 revision 추적이 먼저 끝나는 문제를 확인해 콘텐츠 높이 변경 후에도 추적하도록 보완했다. 새로운 타이머나 애니메이션은 없다. 음수 화면 원점과 작은 viewport에서는 caret 위·아래의 실제 가용 공간을 선택한다. 주요 조작은 48px 이상이며 그보다 작은 물리 viewport에는 전체 버튼을 표시할 수 없다.

## 통합 검증 — 2026-12-09

- WSL Marshmallow, Node v24.23.0: `node --test tests/test_ime_lookup_logic.js`의 3개 테스트 통과. 테이블/입력 정체성, popup 경계, 최소 스크롤을 검사한다.
- PySide6/Qt 6.12.1, offscreen/software: `ime_lookup_revision` 8/8, `ime_candidate_view` 4/4 통과, QML 경고 0개. 수에는 각 suite의 init/cleanup이 포함된다.
- `tests/render_sugar_ime_candidates.py`는 Wave0–4의 `render_scene`과 `EvidenceWarnings`를 재사용한다. 기존 안전한 URI 치환과 ready/captured 경고 보고 계약을 유지하며 Python 3.9 문법 검사를 통과했다.
- 실제 생산 후보뷰와 합성 provider로 낮/밤 PNG 8개, MP4 2개, JSON 4개를 생성했다. 각 모드에서 12회 클릭과 revision 소비, cursor-only 갱신 시 delegate 유지, 마지막 후보 노출 및 선택을 확인했다. 두 모드의 warning/binding error는 모두 0개다. 로컬 산출물은 `/tmp/mm-w5-ime-1433`이다.

설치 목록에는 `ImeCandidateList.qml`, `ImeLookupLogic.js`가 필요하며 메인 통합 작업에서 처리한다. 기존 `ImeState.send` 직접 호출도 네 번째 인수로 해당 `lookupSession`을 전달해야 한다. PR의 신규 evidence workflow는 이 범위에서 추가하지 않았다. 렌더러는 기존 `sugar_evidence.py`, PySide6-Essentials 6.12.1, ffmpeg를 사용한다. 실제 Fcitx/Wayland 세션, 물리 입력 지연, GPU 성능은 검증하지 않았다.
