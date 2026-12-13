# 말로 Phase 0 프로토콜 및 신뢰 경계

## 실행 (설치 불필요)

저장소 루트에서:

    python3 -B -m mallow_agent

stdout은 JSON Lines 응답만 사용한다. stdin으로 한 줄씩 요청한다.
예시(실제 시스템에는 아무 영향 없음):

    {"version":1,"id":"1","op":"hello"}
    {"version":1,"id":"2","op":"chat","prompt":"라벤더 테마로 꾸며줘"}
    {"version":1,"id":"3","op":"theme.snapshot"}

chat 응답의 proposal.id와 proposal.baseRevision을 신뢰된 UI에서 표시/검토한 후 아래 요청을 직접 구성한다.

    {"version":1,"id":"4","op":"approval.accept","proposalId":"<응답의 id>","revision":0}
    {"version":1,"id":"5","op":"theme.undo","revision":1}

OpenAI opt-in 및 선택형 QML 창 사용법은 [AI 연결](../AI-PROVIDERS.ko.md)을 참고한다. hello의 mode는 openai 등록 시 connected-preview가 된다. provider 오류는 credential-unavailable, provider-auth, provider-rate-limit, provider-timeout, provider-network, provider-rejected, provider-incomplete, invalid-provider-reply 등 고정 코드만 전달한다. 현재 동기식 단일 요청이며 취소는 host가 child를 종료한다.

## 규격

모든 요청: version=1 (정수), id=1~64 ASCII 영숫자/점/하이픈/밑줄, op. 모르는 필드·op, 중복 키, NaN/Infinity, 과대 입력을 거절한다. 응답: version, id (파싱할 수 없을 때 null), ok, result 또는 error.code.
UTF-8 한 줄 최대 65536 bytes (줄바꿈 포함); 과대/미완성 프레임은 오류 후 프로세스 종료한다.
동시에 하나의 stdin 요청만 처리한다. stdin EOF 시 상태/승인 폐기. 응답은 요청 순서대로 보낸다. 요청 ID는 상관관계용이지 재실행 방지 토큰이 아니다. 승인 ID는 120초, 1회, 프로세스 한정이며 revision에 결합된다.
실패/오류에 원본 프롬프트·예외 전문·비밀을 넣지 않는다. 재시작 시 mock 상태가 초기화된다.

| op | 필드 (공통 제외) | 동작 |
| --- | --- | --- |
| hello | 없음 | 프로토콜 및 provider/도구 capability |
| theme.snapshot | 없음 | 가상 테마와 revision |
| chat | prompt, 선택 provider=mock 또는 opt-in openai | 제한된 provider 응답. 최대 1개 도구 제안 |
| approval.accept | proposalId, revision | 보관된 patch만 적용, 재검증; 사용자 UI 전용 |
| approval.reject | proposalId | 보관된 제안 폐기 |
| theme.undo | revision | 직전 mock 상태 복원 (UI 전용) |

mock provider는 라벤더/젤리/현재 테마 등 몇 가지 시연 문구를 처리하며 실제 LLM이 아니다. 오프라인에서 실행 경로를 검증하는 fixture.
프로바이더 도구는 theme.get / theme.preview만 허용. 도구 입력은 strict allowlist, 자료형과 범위를 검증한다. theme.preview는 변경 diff만 보관하고 현재 상태를 변경하지 않는다.
theme.apply, shell.exec, approval.accept 등은 모델 도구가 아니다. 미래 provider의 응답도 동일한 검증기를 통과한다.

## 보안 경계

현재 stdio는 신뢰된 상위 프로세스와 참조 agent 사이의 실험용 전용 파이프다. 인증된 공개 서버·보안 샌드박스·production 승인 UI가 아니다. 모델이나 MCP/웹/문서가 이 파이프에 직접 쓰지 못하도록 실제 연결 시 분리한다.
정책: 공개/허용 읽기 → 명시적 저위험 작업 → 미리보기/승인 → 민감/외부 변경 개별 승인 → 금지. 현재 읽기 및 mock preview만 모델에 허용한다.
모델이 보내는 권한·승인·revision 값은 신뢰하지 않는다. 승인 시 서버 내부 제안을 꺼내 revision과 만료를 검증하고 한 번 소비한다. 승인 ID는 모델 context에 노출하지 않는다.
초기 변경 범위는 SettingsSchema의 일부 외형 필드만 허용한다. colorMode와 색상 의미를 검증하고 unknown/개인 정보/접근성 필드는 거절한다. 현재 mock preview는 실제 QML의 정규화/대비 계산을 대체하지 않는다. 허용 재질·색상 모드 및 불투명도(82–96), 곡률(8–40), 광택(0–100)은 현재 SettingsSchema와 비교하는 회귀 테스트를 둔다.
후속 QML host가 Config.currentOptions와 실제 revision을 제공하고 기존 changeTheme/저장 신호의 성공을 확인한다. 설정 quarantined/저장 중/수동 편집/출력 변경/종료 시 계획을 무효화하고, 외부 상태 변경 이후 무조건 undo하지 않는다. 디스크 직접 덮어쓰기 금지.
실제 실행에서는 capability 검증, 요청 상한, timeout/cancel, 사용자 승인 원문과 diff 표시, 민감한 context의 선택적 전달, 감사 로그 redaction 및 안전한 취소를 추가한다.
