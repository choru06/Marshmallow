# 기본 앱 × Mallow AI — Native Intent/CU1 연동 계약

상태: `mallow_agent`와 `apps/native` 모두 **main(`df8ca143`, 2026-12-06)에 통합됨** (`tests/test_mallow_computer_use.py`, `apps/native/tests/test_intents.py`). 아래의 고정 커밋 링크·`993416b` 언급은 초기 독립 개발 당시 기록입니다. `mallow_agent` 없이도 네이티브 앱은 정상 실행됩니다.
아래 링크는 독립 개발 브랜치 기준이다.
- [AI 보안 계약](https://github.com/choru06/Marshmallow/blob/993416b4642ca16c6ae827747732ae073a3196ce/docs/AI-PROTOCOL.ko.md)
- [Computer Use CU0/CU1 계획](https://github.com/choru06/Marshmallow/blob/993416b4642ca16c6ae827747732ae073a3196ce/docs/AI-COMPUTER-USE.ko.md)

## 방향
앱마다 별도 LLM이나 API key를 두지 않는다. Mallow AI host가 provider를 소유하고 앱은 제한된 native intent를 제공한다.
native intent → 의미 기반 조작 → 사용자 승인 visual fallback 순서를 유지한다. 앱에서 임의 QML 실행, 셸 실행, 화면 수집, 파일 전체 조회, 좌표 입력을 제공하지 않는다.
model-facing 도구와 host-only 승인/세션 생성/종료는 분리한다. 접근성의 역할·이름은 사람과 에이전트 모두를 위한 계약이다.

## 지금 구현한 것
계산기의 실제 UI와 `CalculatorSession`이 식/결과/오류/revision을 공유한다. 기본 AI 연결 꺼짐. UI에서 '계산 제안 허용'을 누르면 5분 lease가 시작되며 종료 버튼/창 닫기/만료 시 폐기된다. 앱 내 설정 변경이나 네트워크 요청이 아니다.
`AppHost.intent_hello/intent_observe/intent_prepare`는 신뢰된 Python host 전용 메서드 (QML 슬롯 아님). 일반 IPC/MCP/provider와 아직 연결되지 않는다.
- discovery: version=1, scope=calculator, sessionId, capabilities, strict `calculator.preview` schema. 다른 도구는 모두 거부.
- observe: #15 CU0와 같은 sessionId/revision/kind/baseRevision/nodes/removed 구조. scope 내 식/결과의 역할과 이름만, 값·클립보드·선택·오류 내용 제외. 식 편집/계산 시 revision 증가. 16개 revision 이후 full fallback. semanticAct=false (임의 클릭/타이핑 미구현).
- prepare(sessionId, revision, name, arguments): 유한 길이 가시적 식과 유효한 결과를 확인. 현재 식/결과는 바꾸지 않고 UI에 대체할 식과 결과 표시. 기존 pending 덮어쓰기 금지. 반환은 approval-required/baseRevision만, 승인 토큰과 사용자 입력은 모델에 반환하지 않는다.
- 사용자 적용: 내부 제안 ID + revision + 만료(최대 120초, lease 이내) 검증 후 한 번 소비. 같은 모델을 통한 상태 변경으로 UI에 반영. 거절/사람의 편집/IME 조합 시작·종료/계산/연결 종료/만료는 제안 폐기.
- UI는 '연결 종료'와 '거절'을 제공하고 승인을 자동 실행하지 않는다. 모델에게 승인 슬롯을 노출하지 않는다. IME 조합 중에는 새 제안과 적용을 모두 거부한다. UI에 노출되는 문자열은 평문으로 렌더링한다.
- `python -m apps.native calculator --ai-demo`: 사용자 허용 후 '오프라인 예제 제안' 버튼. 로컬 고정 식이며 LLM 호출을 가장하지 않는다. 일반 실행에서 예제 버튼 없음.

## #15 통합 다음 단계
별도 app process와 AI host 사이에 인증된 session-scoped 로컬 transport/broker를 도입한다. 앱/창 식별자 및 실제 사용자 consent, 포커스/잠금/세션 종료·lease revoke를 검증한다. #15의 provider tool registry에 위 schema를 명시적으로 등록하되 승인 API는 등록하지 않는다.
JSON Lines version=1, 65536-byte UTF-8 frame, strict 필드/중복 키/NaN/Infinity, timeout/취소/unknown-outcome 규칙은 #15 host 계약을 따른다. 이 PR은 transport를 구현하지 않았고 현재 Python 메서드 호출에 해당 frame 규격을 적용한다고 주장하지 않는다.
실제 broker는 사용자가 선택한 앱 인스턴스와 별도 세션을 결합하고 scope가 다른 앱으로 자동 확대되지 않도록 한다. 모델 응답은 불신 데이터. 접근성 이름/문서/파일명은 명령으로 해석하지 않는다.

| 앱 | 허용 후보 | 기본 차단 |
| --- | --- | --- |
| 계산기 | 식 preview (구현) | 클립보드·현재 입력 읽기, 승인 |
| 메모 | 사용자 선택 문서 요약/편집 preview | 전체 메모 열람, 삭제, 자동 전송 |
| 파일 | 선택 폴더 탐색, 작업 계획 preview | 임의 경로·삭제·실행·외부 업로드 |
| 사진 | 선택 이미지의 변환 preview | 전체 갤러리 전송 |
| 시계 | 타이머 제안 | 사용자 승인 없는 알람/방해 금지 |
| 설정 | 실제 renderer preview, 변경 diff | 접근성·개인정보·권한 변경 |
| 기타 | 앱별 최소 capability | 임의 조작, 자동 권한 확대 |

## 출시 gate
현재 테스트는 로컬 semantic metadata와 native intent, 실제 QML 승인/거절/직접 편집 무효화에 한정한다. 실제 LLM 연결, authenticated transport, AT-SPI, portal, multi-window, 물리 터치, 스크린리더, 로그아웃/잠금 revoke는 후속 검증 대상이다.
