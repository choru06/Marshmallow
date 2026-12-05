# MallowKit Phase 0
일반 Qt Quick 앱을 Quickshell 없이 실행하는 독립 참조 구현. 설치/자동 시작/셸 설정을 변경하지 않는다.

## 실행 (리포지토리 루트)
Python 3.10+, PySide6-Essentials 6.12.1 권장 (기존 CI와 동일).
```sh
python3 -m venv .venv-native
. .venv-native/bin/activate
python -m pip install PySide6-Essentials==6.12.1
python -m apps.native calculator
python -m apps.native gallery --flavour Mint --dark --reduced-motion
```
Qt 플랫폼 플러그인 및 디스플레이 환경은 배포판에 맞게 준비한다.
`--radius 8..40`, `--light/--dark`, `--flavour`, `--reduced-motion`은 실행별 옵션이다. 기본은 시작 시 셸 설정의 팔레트·밝기·반경·모션을 읽고, 파일이 없거나 지원되지 않으면 딸기우유 밝은 테마로 실행한다. 명시한 실행 옵션은 우선하며 파일을 수정하지 않는다. 실행 중에는 설정 파일의 원자적 교체를 감시하여 테마를 갱신하며, 잘못된 파일은 마지막 정상 상태를 유지한다. 시스템 색상 모드 및 저녁 모드도 갱신한다. 명시한 CLI 옵션과 갤러리에서 직접 바꾼 값은 프로세스 내부 우선순위를 유지한다. 사용자 정의 색상, 고대비, 글자 배율 및 표면 역할별 재질 톤은 공통 ThemeCatalog.js에서 해석한다. 글꼴은 실행 중 셸의 나눔스퀘어라운드/SUIT/시스템 선택을 반영하며 등록 실패 시 안전하게 폴백한다. 그래픽 절전 스위치는 셸과 동일하게 켰을 때만 배터리에서 간소화한다. 버튼 눌림 형태(classic/squish/lift/tilt)는 공통 pressResponsePose를 사용하고 사용자 지정 눌림 색상도 공통 팔레트에서 가져온다. 실제 눌림 배경에 맞추어 글자 대비를 검증한다.
갤러리 변경은 현재 프로세스에서만 유지된다. 계산기 입력은 최대 128자, 사칙연산·괄호·단항 부호·소수/과학 표기·후위 백분율(%). 결과를 직접 복사하거나 다음 식에 사용한다. Decimal 34자리 문맥(반올림 가능), 유한한 중간 결과·지수 범위 제한. 공학용은 후속.

백분율은 앞의 숫자 또는 괄호를 100으로 나누는 식 연산자다. 키패드의 % 또는 키보드로 입력한다. 예: `200 × 10% = 20`, `200 × (1 − 10%) = 180`. `200 + 10%`는 220이 아니라 200.1이며, 10% 증가는 `200 × (1 + 10%)`로 계산한다. 나머지 연산이나 연속 %%는 지원하지 않는다.

계산기 상단의 **기록**은 현재 앱 인스턴스의 최근 성공 계산을 20개까지 최신순으로 보여 준다. 같은 식과 결과는 중복 저장하지 않고 맨 위로 이동한다. 식 사용/결과 사용은 입력을 바꾸고 이전 결과와 오류를 비우며 자동 계산하거나 클립보드를 수정하지 않는다. AI 제안은 사용자가 승인한 계산만 기록하며, 기록은 AI 관찰/도구에 제공하지 않는다. 모두 지우기는 확인 후 기록만 지우고 현재 입력과 결과는 유지한다. 기록은 메모리에만 보관하며 창을 닫으면 지워진다.

## 검증
```sh
python -m unittest discover -s apps/native/tests -p 'test_core.py' -v
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python -m unittest discover -s apps/native/tests -p 'test_qml.py' -v
```
실제 Wayland/물리 터치/IME/스크린리더/분수 배율/전체 기존 CI는 별도 검증. QML 모듈 `Marshmallow.Kit 1.0`은 일반 Qt Quick Controls 기반; 외부 앱은 import path에 `apps/native/qml`을 추가하고 theme 계약을 주입한다. Python host는 참조 구현이며 공통 motion.js의 controls 레시피에서 버튼 눌림·복귀 시간, 곡선, 스케일, 이동 깊이를 해석한다. 모션 파일을 읽지 못하면 공간 모션 없이 작동한다. C++ 배포/설치, 네이티브 표면은 기존 MaterialDecoration의 정적 재질·장식 텍스처를 재사용한다. 준비된 surface-glass 셰이더와 QtQuick.Effects로 유리 윤곽과 앱 소유 배경만의 국소 블러를 사용한다. 시스템 전체 데스크톱·다른 창·실제 컴포지터 배경은 캡처하거나 흐리지 않는다. GPU 미지원/고대비/투명도 줄이기/간소화 또는 배터리 정책에서는 안전 폴백한다. 갤러리 탭·메모/휴지통 목록·좁은 화면의 탐색/편집 전환은 MallowPageMotion으로 공통 시트 레시피의 X/Y/스케일/페이드 트랙을 사용한다. 기존 객체를 보존하며 모션 정책 변경 시 즉시 정착한다. MallowPageMotion은 셸 MotionStyle/MotionTransition/KineticDriver 자체를 재사용하여 빠른 반전 시 현재 포즈와 속도를 인계한다. 좁은 화면에서는 이전 슬롯의 퇴장도 그리되 입력/접근성 소유권은 즉시 새 슬롯으로 이동한다. 갤러리 탭도 실제 이전 페이지를 퇴장 완료까지 그리며, 입력과 접근성은 즉시 선택된 페이지로 이동한다. 스크롤 높이는 전환 중 큰 페이지를 유지하고 종료 시 선택 페이지로 복귀한다. 스위치의 직접 드래그는 Qt 위치를 따르고 확정 전환은 공통 settle 곡선으로 정착한다. 버튼과 탭의 압력 트랙은 MallowPressMotion을 공유한다. 확인 대화상자는 Qt의 모달 수명과 공통 컨트롤러의 진입/퇴장을 결합한다. 움직임 줄이기에서는 대화상자 수명을 즉시 전환한다.

## 모듈 API (1.0 개발 후보)
| 구성 | 용도 |
| --- | --- |
| MallowWindow | 시스템 창 장식, 공통 배경·글꼴, host.theme |
| MallowButton / MallowField | 실제 Qt Controls 버튼·입력, 네이티브 포커스와 키보드 |
| MallowCard / MallowLabel | 조용한 데이터 표면·제목·본문 |
| MallowSwitch | 실제 Switch 상태, 키보드·터치·텍스트 이름 |
| MallowTabBar / MallowTabButton | 선택 상태와 네이티브 탭 탐색 |
| MallowConfirmDialog | 모달, 취소 기본 포커스, Esc, 명시적 확인/취소 |

컨트롤은 `required property var theme`으로 검증한 snapshot을 받는다. `MallowWindow`는 host의 `theme` 속성을 사용한다. 앱별 기능은 host/backend에서 구현하고 공통 컨트롤에 넣지 않는다. 텍스트가 없는 버튼·입력은 Accessible.name을 명시한다. 새 컨트롤은 갤러리에 추가하고 실제 키보드/클릭 검증을 연결한다. 아직 SDK API의 호환성 고정/패키징 전 단계다.

## AI와 메모 앱 (후속 개발)
```sh
python -m apps.native calculator --ai-demo
python -m apps.native notes
```
계산 제안은 사용자가 5분 동안 활성화하고 화면의 승인 버튼을 눌러야 적용됩니다. --ai-demo는 고정 식의 오프라인 시연입니다. #15 실제 provider/transport 연결은 아직 없습니다. [연동 계약](../../docs/NATIVE-APP-AI.ko.md).
메모는 여러 문서·제목 및 본문 검색·명시적 저장·변경 취소·휴지통·복원을 지원하며 720px 기준 반응형 앱 내비게이션을 사용합니다. 저장 전 원본을 유지하고 충돌 시 기존/새 초안을 덮어쓰지 않습니다. 충돌한 초안은 '복사본으로 저장'으로 별도 보관할 수 있습니다. 미저장 상태에서 좁은 창의 뒤로가기 및 다른 문서 선택을 막습니다. 저장소는 `$XDG_DATA_HOME/marshmallow/notes/notes.sqlite3` (기본 ~/.local/share)이며 Phase 0에서 기존 셸 메모의 migration/자동 저장은 하지 않습니다. 영구 삭제 없음. 앱 내부에 AI 메모 도구 없음. XDG 전용 디렉터리 0700 및 파일 0600, schema version 및 실제 schema/예상하지 못한 trigger 검증. 앱별 데이터는 테마와 분리합니다. 검색은 한글 자모 조합·악센트 표기의 정규화 및 대소문자 차이를 처리합니다. 여러 단어를 입력하면 순서와 관계없이 제목 또는 본문에 모든 단어가 있는 메모만 표시합니다. 예를 들어 제목이 ‘프로젝트’이고 본문에 ‘금요일’이 있으면 `금요일 프로젝트`로 찾을 수 있습니다. 중복 단어와 여분의 공백은 무시하며, 공백만 입력하면 현재 분류의 전체 목록을 표시합니다. 연속 입력은 짧게 모아 검색하며 Enter로 즉시 검색하거나 검색어를 지워 전체 목록으로 돌아갈 수 있습니다. 메모/휴지통의 일반 목록은 본문을 읽지 않습니다.
목록은 최근 수정순(기본), 오래된 수정순, 제목순으로 정렬할 수 있습니다. 제목순은 NFC 정규화 및 대소문자를 무시한 Unicode 순서이며 빈 제목은 마지막에 표시합니다. 저장한 메모의 '메모 고정'은 본문이나 수정 시각을 변경하지 않고 검색 및 정렬 결과 상단에 우선 표시합니다. 고정 상태는 앱을 다시 열어도 유지되며, 휴지통에서는 우선 표시하지 않고 복원 시 유지합니다. 편집 중에는 저장하거나 변경을 취소한 후 고정/해제할 수 있습니다. 기존 정상 v1 저장소는 트랜잭션으로 v2로 마이그레이션하며 기존 메모·revision·수정 시각을 보존합니다. v1 전용 이전 앱은 v2 저장소를 열 수 없으므로 다운그레이드 전에 별도 백업이 필요합니다. 비정상 스키마는 변환하지 않습니다.
메모 목록 하단의 '백업'에서 저장된 메모 전체(휴지통·고정·수정 시각·revision 포함)를 UTF-8 JSON으로 내보내거나 가져올 수 있습니다. 평문 파일이므로 안전한 위치에 보관하세요. 미저장 초안은 포함되지 않습니다. 내보내기는 새 파일명만 허용하며 기존 파일을 덮어쓰지 않습니다. 로컬 파일 및 하드 링크를 지원하는 파일시스템이 필요합니다. 가져오기는 기존 ID를 건너뛰고 없는 메모만 한 트랜잭션으로 추가합니다(동일 ID의 다른 내용도 기존 메모 유지). 백업 형식 버전 1, 최대 32MiB 및 2000개를 지원하며 오류 시 기존 메모는 변경하지 않습니다. 큰 저장소는 전체 백업이 제한될 수 있습니다. 파일은 앱이 선택한 위치에만 생성되고 별도 서버나 AI에 전달되지 않습니다.
저장된 개별 메모는 편집 화면의 '내보내기'에서 UTF-8 TXT 또는 Markdown(.md/.markdown)으로 저장할 수 있습니다. TXT는 제목과 본문, Markdown은 특수문자를 이스케이프한 제목 헤딩과 원문 본문을 저장합니다. 미저장 초안과 오래된 리비전은 내보내지 않으며 기존 파일을 덮어쓰지 않습니다. 목록의 백업 메뉴에서 TXT·Markdown을 새 메모로 가져올 수 있습니다. 파일명(확장자 제외, 최대 120자)을 제목으로 쓰고 UTF-8 본문은 줄바꿈을 LF로 통일하여 그대로 보관합니다(BOM 제거, Markdown 렌더링이나 링크 실행 없음). 본문 65,536자 제한을 초과하거나 잘못된 파일은 거절합니다. 가져오기는 매번 새 ID를 부여하므로 같은 문서를 반복하면 별도 메모가 생성됩니다. 현재 편집 내용과 검색 조건은 유지합니다. 문서 내보내기는 메타데이터 백업이 아니며, 완전한 복원에는 JSON 백업을 사용하세요.
새 공통 컴포넌트: MallowAdaptivePane (두 영역의 객체 수명 보존), MallowTextArea (평문 편집).
```sh
python -m unittest discover -s apps/native/tests -p test_intents.py -v
python -m unittest discover -s apps/native/tests -p test_notes.py -v
python -m unittest discover -s apps/native/tests -p test_notes_backup.py -v
python -m unittest discover -s apps/native/tests -p test_notes_documents.py -v
```

공통 버튼·탭·스위치는 Enter/Return과 Space를 지원하며 키 반복으로 중복 실행하지 않는다(Enter). 레이아웃에 48 논리 px 최소 크기를 명시한다. 공유 팔레트 해석이 실패해도 네이티브 실제 불투명 표면의 대비를 보정하고 고대비 선택을 유지한다. 기본 4.5:1, 고대비 7:1에서 본문·보조·강조 색과 눌림 상태의 글자를 검사한다.
