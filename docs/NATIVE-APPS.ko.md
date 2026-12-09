# Marshmallow Native Apps — 제품·개발 기획

상태: **main(`df8ca143`, 2026-12-06)에 1단계 구현 통합됨** (`.github/workflows/native-apps.yml`). MallowKit(`qmldir` 15종 등록 + `MallowKeys.js`), 계산기(기록·AI intent demo), 메모(리터럴 찾기/바꾸기·Markdown 미리보기·태그·초안 복구·백업), 작업 관리자(`processes`, OS-09/OS-35)가 [`apps/native/`](../apps/native/README.ko.md)에 구현되어 있습니다. 아래 본문의 `4c5c224`·열린 PR 표기와 16종 전체 기획은 장기 로드맵 문맥으로 유지합니다.
전체 16종 앱이 모두 구현되었다는 의미는 아닙니다. 파일 관리자 첫 단계는 `python -m apps.native files`로 실행하는 탐색기(홈·경로·이동 기록·목록/격자·이름 필터·크기/수정 시각 정렬·경로 복사·UTF-8/PNG/JPEG/BLEND(비압축/GZIP/Zstandard) 빠른 미리보기 및 이미지 캐시·격자 자동 썸네일·기본 앱 열기·반응형 장소 사이드바·영구 즐겨찾기·독립 탐색 탭)이며, 새 폴더·이름 변경·단일 파일 복사/취소를 지원합니다. 동일 파일시스템의 일반 파일 이동과 복사 진행률을 지원합니다. 다른 파일시스템으로 이동·폴더 복사·영구 삭제·장치 관리·기본 연결 등록은 후속 단계입니다.

파일 관리자의 앱 전용 휴지통은 소유한 단일 링크 일반 파일을 같은 파일시스템에서 옮기고 원래 경로에 덮어쓰기 없이 복원합니다. **파일 작업 → 휴지통으로 이동**에서 확인하고 **장소 → 휴지통**에서 복원합니다. 저장 위치와 제약은 [파일 관리자 사용 안내](../apps/native/README.ko.md#파일-관리자--탭-탐색-및-파일-작업)에 설명합니다. 시스템 공용 휴지통 연동과 영구 삭제는 별도 범위입니다.

## 제품의 약속
KDE 앱 위에 스타일을 씌우는 것과 달리, 정보 구조·탐색·편집·입력·오류 복구까지 직접 설계한다.
마시멜로의 우유빛 표면, 코코아색 글자, 말랑한 인터랙션을 계승하되 내용 영역은 차분하게 둔다.
처음 쓰는 사람도 기능 이름으로 찾고, 터치와 키보드 모두 같은 일을 할 수 있어야 한다.
KDE를 제거하지 않아도 앱을 쓸 수 있으며 독립 Wayland에서도 같은 UI가 작동해야 한다.
앱의 표시 이름은 파일·사진·메모 등 일반적인 한국어로, 제품명은 Marshmallow Apps, 공통 UI는 MallowKit으로 제안한다.

## 기존 리포지토리와 연결
- [제품 방향](PRODUCT-DIRECTION.ko.md), [디자인 가이드](DESIGN.ko.md), [앱 스타일](../apps/README.ko.md)을 계승한다.
- `source/design.json`, `source/palettes.json`, `source/dark-palettes.json`을 공통 토큰 원본으로 유지한다.
- #7 통합 및 #8 저장 복구를 기준으로 삼는다. #2~#5의 기능은 #7 통합을 통해 현재 소스에 반영된 범위만 사용한다.
- #9 RDP: 원격 연결 앱의 백엔드 후보. #10 런타임: 공통 오류/취소 계약. #11 Kinetic Motion: 제스처와 속도 인계. #12 재질/블러: capability 및 불투명 fallback. #13 클립보드·전원·색상: opt-in 연동. #14 standalone: 읽기/쓰기 capability 구분. #15 AI: 승인 및 revision 기반 도구 계약. 모두 열린 PR이며 병합을 가정하지 않는다.
- `refactor/standalone`은 별도 Rust IPC 경로. Plasma와 독립 세션 양쪽에 동일 앱을 제공하고 compositor 특수 기능은 adapter 밖으로 노출하지 않는다.
- Quickshell Scope/FileView/Process를 일반 앱 QML에서 직접 import하지 않는다. 기존 `apps/lab`, QSS, GTK3, 브라우저 스타일은 유지한다.

## 16종 라인업 및 우선순위
| 단계 | 앱 / 대체 대상 | MVP | 출시 후 확장 / 백엔드 후보 |
| --- | --- | --- | --- |
| 1 | 계산기 / KCalc | 식 입력, 기본 사칙연산, 괄호, 복사, 오류 복구 | 단위·색상·날짜·비율 도구, 공학용 |
| 1 | 메모 / KNotes | 여러 메모, 자동 저장, 검색, 휴지통 | Markdown, 체크리스트, 위젯 공유 / SQLite |
| 1 | 시계 / KClock | 타이머, 스톱워치, 알람 | 집중 모드, 기존 TimerState·아일랜드 공유 |
| 1 | 날씨 / KWeather | 지역 opt-in, 현재·예보, stale 표시 | 기존 WeatherProvider 계약 재사용 |
| 2 | 파일 / Dolphin | 홈·장치·탭·목록/격자·검색·복사/이동·휴지통 | 분할 보기, 색상 태그, 3D 프로젝트 미리보기 / GIO 또는 Qt |
| 2 | 사진 / Gwenview | 폴더 탐색, 확대, 회전, 정보 | 비교, 자르기, 비파괴 편집 / QImageReader |
| 2 | 텍스트 편집기 / Kate·KWrite | UTF-8 텍스트, 탭, 검색, 저장 | 인코딩/줄바꿈 보존, 구문 강조 / Qt |
| 2 | 화면 캡처 / Spectacle | 전체/영역, 지연, 저장·취소 | 사진 편집·portal / 기존 capture.py |
| 3 | 캘린더 / KOrganizer | 월·주·일, 로컬 일정 | 반복·시간대·ICS/CalDAV / libical |
| 3 | 음악 / Elisa | 로컬 음악, 큐, 재생 | MPRIS·앨범·목록 / Qt Multimedia |
| 3 | 동영상 / Haruna | 로컬 재생, 탐색, 자막 | HDR capability·트랙 / Qt Multimedia 또는 libmpv |
| 3 | 문서 뷰어 / Okular | PDF 열기·검색·페이지 | 주석·인쇄·지원 포맷 / Qt PDF |
| 4 | 터미널 / Konsole | PTY, 탭, 키보드, 종료 확인 | 접근성·스크롤백 / 검증된 터미널 엔진 |
| 4 | 설정 / System Settings | 모양, 움직임, 기기 상태 | NetworkManager·BlueZ·UPower·PipeWire, 미지원 외부 연결 |
| 4 | 앱 스토어 / Discover | 목록, 상세, 설치 확인·취소 | PackageKit·Flatpak, 출처/권한/업데이트 |
| 4 | 원격 연결 / KRDC | RDP 프로필, 연결·종료 | #9 FreeRDP, Secret Service, HiDPI |
| 5 | 앱 공통 AI | 사용자 호출·정형 도구 | 승인·취소·감사·로컬 처리 |

파일·사진·설정은 대표 화면으로 병행 설계하되 파일 삭제·장치 쓰기부터 시작하지 않는다. 파일 MVP 전 복사/이동의 충돌·취소·용량 부족·심볼릭 링크·외장 제거·휴지통 복원을 검증한다. 시스템 설정은 실제 capability만 광고한다.

## 디자인
4/8/12/16/24/32/48 논리 px 간격, 기본 16px 반경, 주요 터치 영역 48×48, 14–16px 본문, 24px 섹션.
네 팔레트 및 밤 테마, 나눔스퀘어라운드/SUIT, WCAG 4.5:1 텍스트 목표, 보이는 초점, 키보드/IME 우선.
데스크톱은 사이드바+본문+선택적 inspector; 좁은 창은 한 열과 명확한 뒤로가기. 파일은 카드 남용을 피하고 목록 밀도를 선택 가능하게 한다.
모달·팝오버만 떠 있는 그림자, 데이터 표면은 조용한 단색. 유리/스퀴클/장식은 실제 지원 확인 후 제한적으로 적용한다.
앱 아이콘은 기존 Paper 언어를 확장하고 한눈에 실루엣을 구분한다. 마스코트는 빈 상태/안내에만 둔다.
창 장식은 시스템 제공을 우선하며 클라이언트가 닫기/최대화·Wayland 배치를 임의로 흉내 내지 않는다.

## 통합 아키텍처
```
app process (Qt Quick/QML)
    -> MallowKit (순수 QML, theme contract, native controls)
    -> app model (typed slots/signals; local service adapters)
    -> shared services (versioned IPC / D-Bus, capabilities)
    -> Linux services / Plasma or standalone
```
Phase 0은 기존 PySide6 테스트 환경과 동일한 참조 host로 구현한다. C++/Qt+CMake 배포는 후속 검토하며 QML API와 앱 모델 계약을 재사용한다.
Qt Quick Controls의 입력·포커스·접근성을 유지하고 배경만 디자인한다. 앱과 셸을 별도 프로세스로 두며 셸 종료가 앱을 종료시키지 않는다.
공용 토큰 원본을 읽고 설정 UI는 초기 참조 앱 내부에서만 동작한다. 실제 셸 설정 live sync는 다음 단계다.
테마 서비스는 버전, revision, 검증된 snapshot, 변경 신호, 오프라인 마지막 정상 값, 명시적 적용 및 저장 확인을 제공해야 한다.
개인 메모/할 일/타이머/위치/AI 키는 외형 snapshot에 절대 포함하지 않는다. 기존 Config의 사적 데이터와 경합하지 않도록 migration 전 원본 백업/읽기 전용 검증/단일 작성자/rollback을 설계한다.
SQLite는 앱별 XDG data, 설정은 XDG config, 캐시는 XDG cache. 개인 데이터와 서비스 오류를 분리하고 원본 덮어쓰기 전 명시적으로 확인한다.
앱간 연동은 MPRIS, freedesktop desktop entries, MIME, portal을 우선한다. 마시멜로 전용 activity 등록은 progress/complete/cancel만 제한된 스키마로 전달하며 파일 경로나 개인 텍스트는 기본 미공개다.
AI #15는 모델이 아니라 신뢰된 host가 app action을 승인/검증/실행한다. 임의 코드·명령 실행이나 숨은 데이터 읽기는 제공하지 않는다.

## Phase 0 포함 및 제외
포함: 독립 QML 모듈(Window/Button/Field/Card/Label/Switch/TabBar/TabButton/ConfirmDialog), 토큰 검증·명시적 색/반경/모션 선택, 컨트롤 갤러리, 독립 계산기, 오프라인 테스트·offscreen Qt smoke.
제외: 실제 테마 service, 셸 코드 수정, 전역 설치/MIME 기본값 변경, 재질/제스처 이식, 앱 스토어, AI 실행, C++ 배포.
계산기는 런처용 검색 parser와 구분한다. 전용 식은 날짜처럼 보이는 뺄셈도 계산해야 하며, 소수 연산·중간 overflow·입력 상한과 오류를 명시한다.

## 단계별 gate
0. 실제 Qt import 및 입력 테스트, 네 팔레트×밤/낮, 320px 창, 기본 기능과 접근성. 기존 CI 회귀 확인.
1. 앱별 독립 프로세스와 XDG 데이터 계약, 메모/타이머 단일 소유자 및 migration. 설치는 opt-in, 제거는 사용자 데이터 보존.
2. 파일/사진/편집의 원본 보호와 취소·복구, MIME/desktop entry 명시적 등록, 실기기 검증.
3. 포맷·코덱·타임존·MPRIS 검증, 네트워크와 권한 실패 처리.
4. KDE/standalone capability matrix, portal·IME·분수 배율·잠금 화면·Polkit·패키지 롤백 검증.
5. AI 도구 schema와 권한/동의·revision·undo, 개인정보/오프라인 검증.

공통 release gate: 한국어 IME, 스크린리더, 키보드, 마우스, 물리 터치, 100/125/150/200% 배율, 다중 출력, 재시작·절전·저장 실패, reduced motion, 성능 측정.
CI/offscreen은 물리 기기 인증이 아니다. 기존 KDE 앱·기본 연결·고정 앱은 자동 변경하지 않는다.

## 후속 구현 (Phase 1 일부 / AI Native Intent)
[앱 AI 연동 계약](NATIVE-APP-AI.ko.md): #15 최신 CU0/승인 모델에 맞춘 계산기 native intent와 redacted semantic observation. 실제 provider/transport 미연결. 모델 승인·임의 조작 금지.
메모 MVP는 명시적 저장으로 시작하며 자동 저장과 기존 셸 메모 migration은 별도 검증 후 진행한다. SQLite CAS revision, 다중 문서, 제목 검색, 휴지통/복원, 720px 반응형 탐색. 메모 host에는 AI intent API를 등록하지 않는다. 제목/본문은 앱 안에서만 처리하며 외부 전송 없음. 


## Files 이전 스택 통합 상태

닫은 탭은 새 목록을 조회하면서 원래 위치·탐색·검색·유형·보기 상태를 복원한다. 720×720 이상의 분할 창에서는 일반 파일을 확인 후 양방향 복사·이동하고 양쪽 목록을 갱신한다. 파일·폴더 속성은 취소 가능한 제한 집계와 부분 결과를 표시한다. 큰 PNG의 progressive/box 축소는 기존 Blender·RGBA·썸네일 취소와 공존한다.

ZIP 생성·추출·탐색·CRC는 기존 archive 엔진과 Files 어댑터를 공유한다. 카탈로그의 선택 런타임은 현재 구현을 유지하며 구형 누적 스택의 중복 전송·런타임 엔진은 추가하지 않는다. 비교한 고정 커밋, 미검증 경계와 CI 후속 연결은 [Files 통합 기록](FILE-PR-SYNTHESIS.ko.md)을 참조한다.
