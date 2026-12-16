# Marshmallow AI — 말로(Mallow) 제품·개발 기획

상태: Phase 0 참조 구현 및 Phase 1 실험용 API/패널(`mallow_agent/`)이 **main(`df8ca143`, 2026-12-06)에 통합됨** (`.github/workflows/mallow-ai-foundation.yml`). 아래 본문의 `4c5c224`·열린 PR #9–#15 표기는 초기 통합 전 기획 문맥으로 유지합니다.
기존 셸은 AI 연결 없이도 그대로 동작해야 하며, 별도 선택형 QML 창(`python3 -B -m mallow_agent.panel`)은 MallowKit·로컬 테마 설정을 읽되 실제 셸 설정은 수정하지 않습니다.

## 제품 방향

마시멜로를 예쁜 터치 셸에서 사용자의 취향과 작업을 이해하는 AI 네이티브 데스크톱으로 확장한다.
시리의 자연어 시스템 제어, Dots의 지속 작업, Pickle·Aside에서 영감을 받은 일상형 비서와 승인 가능한 작업 대행을 결합한다. 외부 제품의 내부 구현이나 구독 호환을 가정하지 않는다.
제품 방향은 [기존 제품 원칙](../PRODUCT-DIRECTION.ko.md)을 따른다: 쉬운 시작, 적용 범위 공개, 복구, 접근성 우선.

### 사용자 경험
- Assistant: 독/전역 단축키/아일랜드에서 호출. 대화·음성·앱·창·기기 제어.
- Stylist: 원하는 느낌을 말하면 기존 재질, 팔레트, 장식, 모션 및 위젯 조합을 제안한다. 같은 QML 렌더러의 실제 미리보기, 변경점 비교, 적용, 저장 완료 확인, 되돌리기.
- Memory: 명시적으로 허용한 취향/프로젝트/규칙만 로컬 저장. 기억 보기·수정·삭제 및 일시 대화.
- Agent: 시간/이벤트 기반 작업. 최초에 레시피를 작성하고 승인 이후에는 가능하면 로컬 규칙으로 실행.
- Vision: 사용자 선택 영역/파일만 분석. Portal·컴포지터 지원 범위를 확인하고 잠금 화면·인증 입력·RDP 화면은 기본 제외.

아일랜드는 듣기/생각하기/승인 대기/진행/완료를 보여 주되 타이머·중요 알림의 기존 우선순위를 존중한다.
확장 패널은 대화/진행 중/기억 탭, 작업 취소, 데이터 전송 범위 및 모델 상태를 제공한다.
기존 Mascot.qml과 디저트 모션을 재사용하며 reducedMotion, 키보드, 48 논리 px 터치 영역을 우선한다.

실험용 AI 미리보기 창에서는 `기본 말로`와 `SD 말로`를 선택할 수 있다. SD 말로는 `테마 따라가기`에서 현재 셸 테마의 강조색을 리본 장식에 반영하며, `기본 색상`은 중립색 원본을 유지한다. 이 선택은 AI 미리보기 창의 로컬 설정에만 저장된다. SD 그림은 단일 일러스트의 지정 영역을 색 보정하는 초기 구현으로, 분리된 표정·의상 레이어나 캐릭터 애니메이션은 아직 제공하지 않는다.
AI 테마는 기존 디자인 언어를 보존하고 사용자 데이터(메모·할 일·고정 앱)와 접근성·동작 설정을 암묵적으로 변경하지 않는다.

## 기존 코드 연결 지도

| 기존 경로 | 연결 계획 |
| --- | --- |
| companion-shell/shell.qml | 공유 AssistantState, 단일 세션/다중 화면 상태 |
| ScreenShell.qml / Island.qml / Mascot.qml | 활성 출력 패널, 기존 활동 우선순위, 단축키 충돌 검사 |
| Config.qml / SettingsSchema.js / ThemeCatalog.js | 검증된 patch, changeTheme, 저장 성공/실패, undo |
| TimerState.qml / TasksState.qml / DeviceState.qml | 기존 상태 및 직렬화 API 재사용 |
| AppLabState.qml / WidgetLayout.js | 앱 외형·선언형 위젯; 별도 미리보기 |
| BridgeProcess.qml / ActionQueue.js / bridge.py | 제한된 기능 탐지, timeout, 결과 재확인 |
| standalone/rust / #14 | WindowBackend capability 및 검증된 IPC, compositor별 제한 |

main의 #7 통합과 #8 복구를 기준으로 하되 #9(RDP), #10(런타임), #11(모션), #12(재질), #13(세션 편의), #14(standalone IPC)를 병합된 기능으로 가정하지 않는다.
refactor/standalone은 별도 개발 경로이며 AI가 두 백엔드에서 같은 계약을 사용하도록 한다.

## 아키텍처

QML UI → 신뢰된 로컬 host → 별도 agent process → provider adapter / policy / tool registry → 기존 QML 및 시스템 backend.
QML 렌더 스레드에서 네트워크·모델 호출 금지. Agent 충돌·오프라인·로그아웃이 일반 셸을 막지 않아야 한다.
장기 런타임은 Rust/Tokio를 후보로 유지한다. Phase 0은 Python 3.9+ 표준 라이브러리 참조 구현으로 계약과 회귀를 먼저 고정한다.
프로덕션 host는 실행자와 모델을 분리한다. 모델 출력은 제안이며 승인이나 직접 실행 권한이 없다. [프로토콜](AI-PROTOCOL.ko.md) 참고.

### 프로바이더
공통 응답/도구 스키마, 취소·timeout, 오류 분류, 사용량/비용 상한과 기능 탐지를 정의한다.
- P0: OpenAI API key, 공식 ChatGPT 로그인은 공식 지원 조건/등록·배포 정책·scope를 확인한 경우만 활성화.
- P1: Claude, Gemini, OpenRouter API key, Ollama local.
- P2: LM Studio 및 명시적으로 설정한 OpenAI 호환 endpoint.
- STT/TTS/vision/image는 독립 capability. fallback은 사용자 승인 없이 다른 클라우드로 데이터를 전송하지 않는다.
- 구독 로그인과 API 결제는 구분한다. 비공식 토큰 추출, 세션 쿠키 재사용, 지원되지 않는 consumer OAuth 금지.
- OAuth 도입 시 system browser, PKCE/state, loopback 검증, 만료·취소·연결 해제 및 Secret Service/KWallet. 키·토큰은 설정·로그·프롬프트에 금지. 공식 문서 및 실제 등록 가능성을 후속 PR에서 검증한다.

## 출시 단계 (완료 기준)

| 단계 | 범위 및 gate |
| --- | --- |
| 0 | mock provider, schema, deny-by-default policy, 버전 IPC, preview/승인/undo/회귀. 외부 I/O 없음. |
| 1 | 실제 API adapter와 키 관리, streaming/cancel, timeout·비용 제한, 한 출력의 대화 패널. 키 미등록·오프라인에서 셸 정상. |
| 2 | 실제 Config 연결, 같은 renderer 미리보기, revision 재검증, 저장 실패 복구. 테마 변경 전후 개인 데이터 동일. |
| 3 | 앱 실행·타이머·기기·창 도구, capability 필터, 실제 Plasma 및 standalone 테스트. |
| 4 | push-to-talk/STT/TTS/선택 화면 Vision, portal 동의·명시적 전송 표시·취소. |
| 5 | SQLite 기억 및 스케줄러, 사용자 승인 recipe, sleep/resume·중복 방지·실행 이력. |
| 6 | MCP·외부 서비스 및 declarative UI. 임의 QML/JS/셸 실행 금지; 제한된 노드·action schema. |

AI Stylist를 첫 번째 차별화 기능으로 출시한다. 3D 작업 모드 예: Blender 실행, 승인된 작업 테마, 집중 타이머, 종료 시 사용자가 이후 직접 바꾼 상태는 덮지 않고 복원.
모든 단계에서 실제 기기/Wayland, 다중 출력, 한글 IME, reduced motion, 잠금, 네트워크 장애와 취소를 별도 검증한다. Phase 0 성공을 제품 기능 출시나 실기기 인증으로 간주하지 않는다.

## Agent Desktop (병행 개발)
말로뿐 아니라 외부 AI 에이전트가 마시멜로를 안정적으로 사용할 수 있도록 [Agent Desktop / Computer Use](AI-COMPUTER-USE.ko.md)를 추가한다.
기존 native intents → semantic UI/AT-SPI → 승인된 portal visual fallback을 사용한다. Agent Workspace 및 scope/lease 기반 입력을 설계하되 사용자 데스크톱과 보안 경계를 분리한다.
CU0 오프라인 synthetic workspace는 실제 셸이나 대화 provider와 연결하지 않고 semantic observe/act/delta 계약을 검증한다.
