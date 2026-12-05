# Mallow AI 연결 (실험용)

기본은 인터넷에 연결하지 않는 mock이다. OpenAI 어댑터는 모델 ID를 직접 지정한 경우에만 등록된다.
키 미등록, 인증 실패, 네트워크 실패, 한도 초과에서도 다른 프로바이더로 자동 전송/재시도하지 않는다.
현재는 단일 요청/단일 응답이다. 스트리밍, 대화 기록, 사용량 집계, OAuth, 실제 설정 쓰기는 미구현.

## API 키 준비 (Linux Secret Service)

KWallet 또는 GNOME Keyring 등 Secret Service 호환 서비스와 `secret-tool`(libsecret)이 필요하다.
OpenAI Platform에서 프로젝트 API 키를 생성하고 결제/사용 한도를 먼저 확인한다.
ChatGPT 구독과 API 결제는 별개이며 이 연결은 ChatGPT 로그인 방식이 아니다.

터미널에서 아래 명령을 실행한 뒤 비밀 입력 프롬프트에 키를 붙여 넣는다. 키를 명령행, 일반 설정 파일, QML, 환경변수 또는 Git에 쓰지 않는다.

    secret-tool store --label="Marshmallow AI OpenAI" service marshmallow-ai provider openai

키 제거:

    secret-tool clear service marshmallow-ai provider openai

키는 OpenAI 요청 직전에만 읽는다. 키가 없으면 요청을 보내지 않는다. 키가 저장되었는지 확인하기 위해 실제 요청을 자동 발송하지 않는다.

## 선택형 QML 비서 창 (소스 체크아웃)

Python 3.9+, PySide6 Qt Quick/Controls가 필요하다. 배포 패키지·자동 시작에는 아직 포함하지 않는다.
현재 가상 테마만 표시하고 바꿀 수 있다. 실제 Config.qml을 건드리지 않는다.

    python3 -B -m mallow_agent.panel

오프라인 연결 또는 OpenAI 선택 후 계정에서 사용 가능한 모델 ID 입력. 전송 버튼을 눌러야 프롬프트와 현재 가상 테마가 API로 전달된다.
현재/제안 가상 색상·모서리 견본과 필드별 변경 범위를 비교한 뒤 가상 적용/거절/되돌리기. 재질은 이름과 값만 표시하며 실제 QML 셸 렌더링과 동일하다고 주장하지 않는다. 연결 해제나 취소는 세션 프로세스를 종료하며 가상 상태와 승인 ID가 사라진다.
네트워크 요청을 취소해도 이미 서버에서 처리된 요청/비용을 회수한다고 보장하지 않는다. 결과는 평문만 표시한다.

## CLI

    python3 -B -m mallow_agent --openai-model YOUR_MODEL_ID

    {"version":1,"id":"1","op":"hello"}
    {"version":1,"id":"2","op":"chat","provider":"openai","prompt":"라벤더 테마 제안해줘"}

명시된 provider만 사용한다. 기본 chat provider는 mock으로 유지한다.
API는 고정 TLS origin의 Responses API /v1/responses, store=false, max_output_tokens=1024, parallel_tool_calls=false, 한 번의 호출로 제한한다.
store=false가 서비스의 모든 보존을 없앤다는 뜻은 아니다. 사용량·실제 청구는 API 계정에서 확인한다.
실제 키/네트워크를 사용하는 통합 검증은 로컬에서 opt-in으로만 수행한다. CI는 모의 응답과 오프라인 GUI로 검증한다.

공식 API 참고:
- https://developers.openai.com/api/reference/resources/responses/methods/create
- https://developers.openai.com/api/docs/guides/function-calling
- https://developers.openai.com/api/docs/guides/conversation-state

### 미리보기 창 외형

말로 창의 UI는 시작 시 셸의 로컬 팔레트·반경·접근성·모션 설정을 읽고 MallowKit 버튼/입력을 사용합니다. 가상 테마와 실제 UI 외형은 별개입니다. 로컬 설정은 수정하지 않고 AI 요청이나 가상 테마 프로토콜에 포함하지 않습니다. 실행 중 로컬 설정 변경도 감시하며 실제 가상 테마 상태는 유지합니다. 공용 정적 재질·장식과 지원 환경의 유리 윤곽을 적용합니다. 실제 데스크톱이나 타 창의 배경은 캡처하지 않습니다.
