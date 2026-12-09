# Sugar Disclosure Fold

PR #1459 (`origin/design/sugar-disclosure-fold-20261209`, `c195b9e0`)를 공통 merge-base `a71d92b0f9588771014f91f1316386182dcb86b1`부터 비교했다. Wave0–4 통합 HEAD `33069428`의 할당 disclosure 파일은 이 기준과 같았다.

공유 DisclosureSection 헤더는 제목·실시간 상태·아이콘·chevron의 자연 폭을 기준으로 배치한다. 좁은 폭에서는 같은 상태 문구를 둘째 행에 줄바꿈하고 제목도 줄바꿈한다. 48px 최소 헤더, 기존 header action, disclosure motion/controller, reduced-motion 계약을 유지한다. 외부 바인딩이 접어도 본문이 소유했던 초점만 헤더로 복원하며 다른 컨트롤이나 숨겨진/비활성 표면의 초점을 빼앗지 않는다. 수정키 Escape와 IME 조합 중 Escape는 현재 입력 컨트롤에 남긴다.

Qt 6.12 통합 중 부모가 숨겨질 때 아이콘의 유효 visible 값으로 GridLayout 셀을 계산하면 충돌 경고가 발생함을 재현했다. 셀 배치는 symbol 존재 여부로 계산해 가시성에 따른 충돌을 제거했다. RTL/큰 글꼴 검사는 재배치 완료를 기다리고 회전한 chevron의 변환된 사각형으로 경계를 확인한다. RTL fixture에는 자식 mirroring 상속을 명시한다. 기존 상태칩 검사는 Wave4 Sugar Receipt의 숨겨진 성공 표시가 만료되지 않는 계약에 맞췄다.

## 통합 검증 — 2026-12-09

- WSL Marshmallow, Node v24.23.0: `node --test tests/test_disclosure_header_geometry.js`의 2개 테스트 통과. 표시 요소별 자연 폭과 적층 임계값을 검사한다.
- PySide6/Qt 6.12.1, offscreen/software: `hig_templates` 17/17 통과, QML 경고 0개. 수에는 init/cleanup이 포함된다. 220/620px·130% 글꼴·RTL, 외부 접힘 초점 복원, 수정키 Escape, 기존 disclosure 반전/숨김/모션 및 상태칩 회귀를 포함한다.
- `tests/render_sugar_disclosure_fold.py`는 기존 `render_scene`과 `EvidenceWarnings`를 재사용하며 Python 3.9 문법 검사를 통과했다. 낮/밤 PNG 6개, MP4 2개, JSON 6개를 생성했다. 각 모드에서 실제 헤더 클릭 16회의 toggle readback, 620/220px 및 RTL 경계, 외부 접힘 후 헤더 초점을 확인한다. 두 모드의 warning/binding error는 모두 0개다. 로컬 산출물은 `/tmp/mm-w5-disclosure-1459`이다.

설치 목록의 `DisclosureHeaderGeometry.js`는 메인 통합 작업에서 처리한다. PR의 신규 evidence workflow는 이 범위에서 추가하지 않았다. 기존 `sugar_evidence.py`, PySide6-Essentials 6.12.1, ffmpeg가 필요하다. 이번 로컬 결과는 candidate의 offscreen/software 검사이며 paired baseline, 실제 Wayland 세션, GPU 또는 물리 입력 지연 결과는 아니다.
