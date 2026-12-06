# Marshmallow Agent Desktop — AI에 최적화된 컴퓨터 사용

상태: 제품/프로토콜 설계 및 격리된 오프라인 CU0 fixture 구현(`mallow_agent/computer_use.py`)이 **main(`df8ca143`, 2026-12-06)에 통합됨** (`.github/workflows/mallow-ai-foundation.yml`). 실제 Wayland 입력, 화면 수집, AT-SPI, MCP 서버는 아직 미구현입니다.
기준: 초기 AI Foundation PR #15·#14·계산기 native intent 기반 설계. 앞으로는 독립 Wayland 세션과 차기 전용 컴포지터(`compositor/`) 환경까지 capability 계약으로 이어갑니다.
말로는 사람의 비서이고 Agent Desktop은 말로 및 외부 에이전트가 공유할 수 있는 컴퓨터 사용 계층이다. 에이전트가 마시멜로를 사용할 때 화면의 의미를 직접 이해하게 하되, 사용자 통제보다 높은 권한은 주지 않는다.

## 1. 제품 목표

- Semantic-first: 버튼의 역할, 이름, 값, 활성화 여부, 실제 실행 가능한 동작을 기계 판독 가능한 형태로 제공한다. 픽셀 좌표 추측은 마지막 수단이다.
- UI와 API의 단일 의미: 마시멜로의 테마/타이머/창 관리 등은 기존 검증된 내부 함수 및 상태 API를 직접 사용하고, 실제 QML은 같은 동작을 노출한다.
- 최소 관찰: 현재 작업의 선택된 앱·창만 읽는다. 작은 스냅샷, 변경된 노드만 반환하는 delta, 이벤트 기반 변경 대기, 접근성 트리 탐색을 제공한다.
- 정확한 실행: 안정적인 세션 내 식별자, revision, 결과 재조회, 유효한 범위, 취소, 명시적 오류와 재계획.
- 독립 워크스페이스: 사용자 화면과 AI 작업 환경을 논리·실제 격리하고, 사용자 작업과 입력 포커스 경쟁을 줄인다.
- 외부 호환: OpenAI computer tool, Claude 등 에이전트의 좌표 기반 인터페이스와 MCP 등 의미 기반 도구를 어댑터로 연결한다. 특정 모델 계정이나 API에 종속하지 않는다.

## 2. 세 가지 실행 경로

| 경로 | 사용 상황 | 설계 |
| --- | --- | --- |
| Native intent | 앱 실행, 테마 변경, 타이머, 창 배치 | 기존 QML/bridge/Rust typed tool 호출, capability 및 권한 검증 |
| Semantic action | 버튼 클릭, 값 변경, 선택, 일반 앱 탐색 | 자체 QML 의미 트리 + AT-SPI Action/Value/Text/Selection (지원 앱만) |
| Visual fallback | 의미 트리 미지원/캔버스/복잡한 앱 | 선택 창/출력의 portal 화면 스트림, 검증된 스크린샷 좌표계와 제한된 입력 |

자동 전환이 권한 확대로 이어지면 안 된다. 의미 접근이 실패해도 별도 승인 없는 화면 캡처나 원격 입력은 금지한다. 각 관찰·행동의 지원 여부와 범위를 보고한다.
Blender처럼 자체 UI를 렌더링하는 앱은 접근성 지원이 제한될 수 있다. 애드온/앱별 공식 API가 가능할 때 별도 어댑터를 개발하고, 그 외에는 사용자 승인된 시각 경로를 사용한다.

## 3. 관찰 및 실행 계약

관찰은 sessionId, revision, scope, node list, 가능한 action, 역할, 이름, 상태/값을 갖는다. 노드 ID는 내부 앱 식별자/주소가 아닌 opaque session ID이며 세션 종료 후 재사용하지 않는다.
- 전체 관찰 또는 이전 revision 대비 delta. 기록이 사라지면 전체 관찰로 복구.
- 비밀번호 필드, 인증 대화, 클립보드, 비공개 창 제목, 잠금/RDP 화면은 기본적으로 노출하지 않는다. 민감 필드는 접근성 이름/설명/값/스크린샷 모두에서 검토한다.
- 범위 내 visible/enabled 검증, 현재 revision과 노드 재확인. 동작 성공은 실제 postcondition을 확인해야 한다.
- 실제 어댑터에서 부작용 가능성이 있는 요청이 timeout되면 unknown-outcome을 반환하고 재관찰한다. 자동 재실행하지 않는다.
- 화면의 문서·웹·앱 텍스트는 신뢰되지 않은 데이터다. 에이전트 권한 변경, 외부 전송 및 승인 명령의 근거로 사용하지 않는다.

향후 visual snapshot은 captureId, output ID, 시각/만료, logical rect, pixel dimensions, transform, fractional scale, frame revision을 포함한다. 좌표는 해당 캡처의 픽셀 좌표로만 받고 현재 좌표계/출력/세션과 대조한다. 잠금, 회전, resize, focus, portal close 시 이전 캡처를 무효화한다.
스크린샷 자체는 크기/전송량 제한을 두고 별도 바이너리 경로를 설계한다. 큰 이미지 base64를 무제한 JSON Lines에 싣지 않는다. 가능한 경우 region capture, 동일 프레임 감지, delta 및 이벤트로 모델 호출을 줄인다.

## 4. Wayland 및 보안

- XDG Desktop Portal RemoteDesktop + ScreenCast + PipeWire. 입력은 지원되는 RemoteDesktop ConnectToEIS/libei 경로를 우선 검토. Portal 구현 및 compositor별 실제 지원 확인. 권한 우회용 /dev/input, root, 무제한 uinput, 전역 키로거 금지.
- AT-SPI는 앱이 노출한 accessible tree 및 의미 동작을 사용하는 별도의 경로다. 세션 버스에 접근할 수 있다는 사실을 사용자의 허용으로 간주하지 않는다. broker에서 앱/창 범위를 확인한다.
- 별도 Agent Workspace는 독립 Wayland compositor/세션 또는 격리된 테스트 VM을 후보로 삼는다. 워크스페이스 하나나 같은 UID 프로세스만으로는 보안 격리를 주장하지 않는다. 파일·네트워크·클립보드·계정 접근을 분리한다.
- 사용자 UI에서 scope, 앱/출력, 읽기/입력, 네트워크 전송, 제한 시간, 실행 횟수 및 작업 목표를 승인한다. 권한은 모델 응답/문서/외부 MCP client가 스스로 부여할 수 없다.
- 실제 실행은 사용자에게 보이는 진행 상태, 일시정지/중지, 물리 입력 우선, 세션 revoke를 제공한다. 잠금/로그아웃/연결 종료 시 lease 해제. 파일 삭제, 결제, 발송, 인증, 권한 승격 등은 별도 승인/금지 정책.
- 외부 MCP는 같은 broker를 통과한다. 기본 원격 listener 없음. 향후 인증/transport/lease/감사 계약을 먼저 구현하고 model-facing tool과 host-only approval을 분리한다. MCP annotation은 실제 권한 검증을 대체하지 않는다.

## 5. AI 최적화 및 마시멜로 통합

- ScreenShell/Config/TimerState 등 기존 typed actions를 재사용, 실제 저장 완료와 실패를 보고한다.
- QML에 의미 이름/role/action/state를 노출하고, 동적으로 생성되는 카드/버튼의 ID를 UI 수명과 결합한다. 번역 문자열만으로 식별하지 않는다. 키보드 포커스/터치/한글 IME/reduced motion을 사람과 동일하게 존중한다.
- standalone WindowBackend의 지원 기능만 광고하고 #14의 읽기 전용 ext-toplevel backend에 활성화/닫기를 요구하지 않는다. Plasma/Hyprland/Niri/Wayfire/Labwc 등의 차이를 capability로 표현한다.
- 작업용 별도 표시에는 접근성 트리, 현재 창, 마지막 행동, pending approval, 사용자 중지 버튼을 제공한다. 사용자 데스크톱에 AI 모드 강제 테마/모션 변경 없음.
- RDP는 별도 고위험 scope로 보며 실제 Windows 원격 세션 제어는 동의·서버/클라이언트 capability·좌표 변환·보안 경계 검증 전까지 미지원.

## 6. 단계별 계획

| 단계 | 범위 | 완료 gate |
| --- | --- | --- |
| CU0 (이번 PR) | 오프라인 semantic fixture, observe/act/delta, scope 및 stale 검증 | 외부 I/O 없이 결정적 작업 성공, 잘못된 요청·재실행 차단 |
| CU1 | 자체 QML 의미 트리, native intents | 실제 셸과 스냅샷/postcondition 일치, 설정 저장 실패·다중 출력 테스트 |
| CU2 | AT-SPI 브리지 및 지원 앱 탐색 | 선택 앱 밖 노드 불가, 민감 필드 제외, 실제 Qt/GTK/브라우저 지원표 |
| CU3 | Portal 영상·EIS 입력, visual driver | 실기기/회전/HiDPI/잠금/승인/취소 확인, stale capture 차단 |
| CU4 | 격리 워크스페이스 및 작업 lease | 사용자 화면과 입력·파일 분리, 종료 복구 및 kill switch 검증 |
| CU5 | MCP 및 모델별 driver, benchmark | 동일 권한 broker, semantic vs visual 성공률/시간/토큰/데이터량 비교 |

측정: 과제별 성공/오동작/승인 요청 수, action latency p50/p95, 전체 작업 시간, 모델 호출/입력 토큰/스크린샷 bytes, idle CPU/RAM. 실제 측정 전 숫자를 주장하지 않는다. UI 애니메이션 종료를 고정 sleep으로 가정하지 않고 이벤트/상태를 이용한다.

## 7. 지금 실행할 수 있는 CU0

`python3 -B -m mallow_agent.computer_use`

표준 입력으로 JSON Lines 한 줄씩 입력한다. 별도 fixture 프로세스이며 실제 화면/시스템/네트워크/비밀정보에 접근하지 않는다. 자체 샌드박스 보안을 주장하지 않는다. 사람이 선택해서 실행하는 실험용 프로토콜이고 기존 AI 대화 provider에 연결되지 않는다.

    {"version":1,"id":"1","op":"hello"}
    {"version":1,"id":"2","op":"observe"}

hello에서 capability, observe에서 sessionId/revision 및 노드를 얻는다. 실제 응답값을 사용해 아래처럼 호출한다.

    {"version":1,"id":"3","op":"act","sessionId":"<sessionId>","revision":0,"nodeId":"<controls node id>","action":"invoke"}

성공 결과의 observation은 이전 revision 대비 변경분이다. removed에는 제거된 node ID, nodes에는 새롭거나 바뀐 node만 포함된다. act는 항상 최신 revision을 요구한다. observe에 sinceRevision을 넣으면 최근 이력과 비교한 delta를 반환한다. 이력이 없으면 full을 반환한다. close는 sessionId를 요구하며 이후 observe/act가 실패한다.
제공 동작: 가상 제어 센터 열기/닫기, 방해 금지 토글, 밝기 값 변경, 타이머 분 선택 및 시작/취소. 실제 설정을 변경하지 않는다. 사용자에게 드러나는 테스트용 컨트롤만 있으며 좌표/셸/파일/임의 키 입력 도구는 없다.

테스트: `python3 -B tests/test_mallow_computer_use.py`

공식 기술 참고:
- https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.RemoteDesktop.html
- https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html
- https://gnome.pages.gitlab.gnome.org/at-spi2-core/libatspi/index.html
- https://developers.openai.com/api/docs/guides/tools-computer-use
