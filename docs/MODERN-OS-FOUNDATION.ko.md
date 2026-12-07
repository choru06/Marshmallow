# Marshmallow 독립 데스크톱 — 필수 기능 확장 기획서

- 기준: 2026-12-06, main `724777a35d88540ee0aacc5fd68c83e81e7d3711`
- 상태: 개발 제안 및 첫 번째 기능 착수. 전체 구현/실기 검증 완료를 의미하지 않음.
- 대상: 독립 Wayland 세션 우선, 기존 Plasma 호환 경로 보존. 별도 배포판/커널 개발은 범위 밖.
- 상위 기준: [제품 방향](PRODUCT-DIRECTION.ko.md), [로드맵](ROADMAP.ko.md), [네이티브 앱](NATIVE-APPS.ko.md), [디자인](DESIGN.ko.md).

## 1. 문제와 목표

마시멜로는 테마·모션·런처·제어 센터에 강점이 있지만, 사용자가 별도의 DE에 의존하지 않고 일상을 수행할 시스템 관리·복구·파일·하드웨어·입력·접근성 경로가 부족하다. 기존 서비스/프로토콜을 재사용하고 자체 구현은 사용자 경험 및 검증된 adapter에 집중한다. 지원하지 않는 컴포지터/배포판에서 기능을 흉내 내거나 성공으로 표시하지 않는다.

성공 조건: 초보자가 앱 설치/실행, 파일 검색·관리, 네트워크·화면 변경, 권한 확인, 문제 진단, 복구를 터미널 없이 할 수 있다. 키보드/터치 양쪽에서 동일한 주요 작업이 가능하며 기존 데이터와 타 DE 설정을 보존한다.

## 2. 60개 기능 백로그 및 수용 기준

P0: 독립 제품 출시 차단(또는 호스트 기능에 대한 명확한 대체 경로 필수), P1: 핵심 일상 기능, P2: 확장. 현재 상태는 기준 commit 정적 검토이며 실기기 인증이 아니다. 미확인은 제공 여부 확인 후 구현한다. 하나의 거대 PR로 합치지 않는다.

| ID | 기능 | 우선순위 | 기존 범위 및 신규 MVP/합격 조건 |
| --- | --- | --- | --- |
| OS-01 | 통합 설정 | P0 | 제어 센터 존재. MallowKit 독립 앱에서 실제 capability에 따른 설정 페이지·검색·실패/원복. 기존 Config 단일 작성자 유지 |
| OS-02 | 앱 설치/삭제 | P0 | 앱 스토어 기획·호환성 카탈로그 존재. PackageKit/Flatpak adapter, 출처/권한/설치 결과·취소 확인 |
| OS-03 | 시스템 업데이트 | P0 | 셸 사용자 번들 업데이트와 별도. 배포판의 서명된 업데이트, 재부팅 필요 여부, 지원되는 rollback만 노출 |
| OS-04 | 계정 관리 | P0 | AccountsService/PAM/Polkit 경계. 사용자 종류·비밀번호 변경·세션 전환, 마지막 관리자 보호 |
| OS-05 | 로그인 화면 | P0 | 생성형 로그인 프로필 및 잠금 존재. 기존 display manager/greeter 연동 및 인증 실패/세션 선택; 인증 직접 구현 금지 |
| OS-06 | 백업·복원 | P0 | #93/#104 메모·로컬 복구 기반. 선택한 데이터와 설정 백업 manifest, checksum, 복원 미리보기, 덮어쓰기 확인 |
| OS-07 | 개인정보·권한 | P0 | #69 마이크 활동 표시. 카메라/공유 상태와 portal/Flatpak 권한 지원 범위 구분, 사용자 명시 철회 |
| OS-08 | 안전 모드·복구 | P0 | 설치/설정 복구 존재. 반복 크래시 진단, 선택적 최소 모션/기본 설정 임시 세션, 원본 보존 |
| OS-09 | 작업 관리자 | P0 | 기존 시스템 위젯은 총량 중심. 첫 PR: 내 계정의 읽기 전용 프로세스 목록, PID/메모리/상태, 검색/정렬. CPU 사용률·정렬·상세 정보 및 pidfd 종료 요청 개발 후보. GPU 추적·트리 시각화는 후속 |
| OS-10 | 전원 정책 | P0 | 수동 잠금/절전, #133/#141/#146/#152. 자동 DPMS/절전/덮개/최대절전 지원 검증 및 안전 잠금 |
| OS-11 | 통합 파일 검색 | P1 | #63/#98/#128 최근 파일, #155 즐겨찾기, 즐겨찾기 내부 이름 검색(수동·제한형). opt-in 인덱스, 지정 폴더/제외/삭제 및 정확한 파일 열기 |
| OS-12 | Quick Look | P1 | 선택 파일 미리보기, 이미지/PDF 우선, 제한 크기/시간, 실행하지 않음 |
| OS-13 | 파일 관리자 | P1 | 외부 파일 관리자 연동. MallowKit 탭/목록·격자/휴지통, 충돌·취소·용량 부족 시 원본 보존 |
| OS-14 | 스냅 레이아웃 | P1 | 두 창 배치 일부. capability 기반 2/3/4분할, 적용 실패 시 정확한 부분 성공/복구 |
| OS-15 | 영구 작업 공간 | P1 | #142는 동일 세션 한정. desktop ID/출력 선호/정규화 zone manifest, preview 후 재실행, opaque ID 저장 금지 |
| OS-16 | 화면 녹화 | P1 | Screenshot/FileChooser portal 존재. ScreenCast/PipeWire 동의·대상 선택·녹화 표시·취소·파일 확정 |
| OS-17 | 스크린샷 편집 | P1 | 캡처·이력 존재. 비파괴 자르기/주석/모자이크·새 이름 저장, OCR 선택 |
| OS-18 | 이미지/파일 클립보드 | P1 | 텍스트 기록 및 #140. 명시 opt-in, MIME/크기/보관 한도·민감 항목 제외, 기록 일괄 삭제 |
| OS-19 | 알림 세부 관리 | P1 | 알림 서버/이력/DND 존재. 앱별 정책·예약 DND, 긴급 알림 예외 및 소유자 변경 처리 |
| OS-20 | 일정 관리 | P1 | 월간 달력·타이머 존재. 로컬 이벤트/반복/시간대/ICS, 명시적 CalDAV 연동 |
| OS-21 | 공유 메뉴 | P1 | MIME/portal 기반 실제 대상 목록, 파일 권한·취소, 선택 전 전송 금지 |
| OS-22 | 파일 작업 진행 | P1 | 실제 작업 ID/진행/취소/오류, 아일랜드 연동; 허위 진행률 금지 |
| OS-23 | 전역 단축키 편집 | P1 | #92 설정 연결. 프로필별 편집, 충돌/예약 키 검증, 복구 키 보호 |
| OS-24 | 앱 폴더/정렬 | P1 | 분류·고정 존재. 드래그/키보드 동등 조작, 자동 정렬 복구 |
| OS-25 | 다중 출력 설정 | P1 | #117/#148, 단일 배율·회전, 토폴로지 읽기. 해상도/주사율/배치/복제 및 15초 독립 원복 |
| OS-26 | HDR·VRR | P1 | compositor/GPU/출력 capability 확인, 실제 모드 검증 및 SDR 복귀 |
| OS-27 | 색상 관리 | P1 | ICC 프로필 조회/선택/해제, 출력별 적용·측정 색 관리 범위 명시 |
| OS-28 | VPN | P1 | NetworkManager 지원 플러그인 목록·연결/해제/오류, 비밀 저장소 사용 |
| OS-29 | 고급 네트워크 | P1 | 개인 Wi-Fi, #157 보안 유형 구분. DNS/IP/프록시/숨김 SSID/802.1X 입력·검증·복구 |
| OS-30 | 핫스팟 | P1 | 지원 어댑터만, WPA 보호 기본, 명시적 연결 공유 및 종료 |
| OS-31 | 프린터/스캐너 | P1 | CUPS/SANE 실제 발견·상태·큐 및 실패 안내 |
| OS-32 | 저장 장치 관리 | P1 | #61 목록, #127 unmount. UDisks 정상 마운트/안전 제거/암호화 장치·마운트 상태 확인 |
| OS-33 | 카메라 | P1 | 장치/지원 형식 조회, 명시적 preview 시작/종료, 점유/권한 오류 |
| OS-34 | 고급 오디오 | P1 | #113 입력 선택, #137 앱별 믹서, #153 확인 분리. 앱별 라우팅/밸런스/마이크 테스트 |
| OS-35 | GPU 관리 | P1 | 총량 위젯과 구분. DRM/sysfs 지원 감지, 앱별 GPU 선택은 검증된 offload 경로만 |
| OS-36 | 펌웨어 업데이트 | P1 | fwupd 지원 기기/서명된 업데이트, 전원·재부팅 요구/실패 안내 |
| OS-37 | 가상 키보드 | P1 | Fcitx5 Kimpanel 후보 표시와 구분. input-method/text-input capability, 한글 자동 호출/가림 방지 |
| OS-38 | 자동 회전 | P1 | 수동 회전 존재. IIO SensorProxy, 회전 잠금·히스테리시스·원복 |
| OS-39 | 태블릿 모드 | P1 | 터치 셸 존재. 지원 switch/센서와 수동 선택, 물리 키보드 연결 시 전환 |
| OS-40 | 멀티터치 제스처 | P1 | 기존 셸 및 compositor 제스처. 충돌 감지·설정·보이는 대안 |
| OS-41 | 스타일러스 | P1 | libinput/compositor 지원 감지, 버튼·필압·팜 리젝션 검증 |
| OS-42 | 화면 읽기 | P1 | 접근성 이름 존재. AT-SPI/Orca 실사용, 초점·알림·동적 내용 읽기 |
| OS-43 | 확대경 | P1 | #156 Hyprland 돋보기 Draft. 지원 백엔드 확장, 전역 원복 경로 보장 |
| OS-44 | 색각 보정 | P1 | 고대비/테마 보정 존재. compositor 색각 필터 지원, 원본 복귀 |
| OS-45 | 입력 보조 | P1 | 고정/느린 키·마우스 키 지원 탐지, 즉시 해제·키보드만 조작 |
| OS-46 | 터치패드 | P1 | #92 외부 설정 연결. 독립 adapter로 스크롤/감도/팜 리젝션·복구 |
| OS-47 | 근거리 파일 전송 | P2 | KDE Connect 등 검증된 프로토콜, 기기 인증 및 수락·취소 |
| OS-48 | 모바일 알림/클립보드 | P2 | opt-in 페어링, 민감 데이터 제외, 연결 해제 즉시 중단 |
| OS-49 | 모바일 원격 제어 | P2 | 명시적 동의, 세션 표시·중단 및 잠금 시 철회 |
| OS-50 | 자동화 편집기 | P2 | 선언형 허용 작업·preview·사용자 승인, 임의 명령 기본 금지 |
| OS-51 | 집중 모드 | P2 | 집중 타이머/DND 존재. 앱/작업별 정책·일정, 사용자 변경 우선 |
| OS-52 | 외부 아일랜드 API | P2 | 등록된 provider의 진행/완료/취소, ID/소유권/수명·rate limit |
| OS-53 | 위젯 SDK | P2 | 기존 내장 위젯과 구분. 버전 API·권한·격리·크기 제한 |
| OS-54 | 테마/플러그인 스토어 | P2 | 로컬 JSON 테마 존재. 서명·출처·호환성·삭제, 임의 코드 자동 실행 금지 |
| OS-55 | 게임 모드 | P2 | 전원 모드 기반. 사용자 opt-in, GameMode 지원 및 종료 시 복원 |
| OS-56 | 음성 입력/자막 | P2 | 명시 마이크 동의, 로컬 처리 우선, 언어/오류/중지 |
| OS-57 | OCR 검색 | P2 | 사용자 지정 폴더·로컬 OCR·취소/인덱스 삭제, 문서 보존 |
| OS-58 | AI 실제 앱 조작 | P2 | #15/#16 기반·fixture 존재. 신뢰 host 승인, AT-SPI/portal, revoke·잠금 |
| OS-59 | 비밀번호 저장소 | P2 | Secret Service 연동, 별도 암호창, 평문/로그 저장 금지 |
| OS-60 | 패스키/생체 인증 | P2 | PAM/fprintd/FIDO 지원 경로 재사용, 암호 fallback, 인증 우회 금지 |

## 3. 기존 열린 PR과 병행 작업

기준 시점 열린 PR 40개. 우선 통합 검토: #133 자동 잠금, #141/#146 전원 정책, #127 마운트 해제, #137/#153 오디오, #120 시간, #112 자동 시작, #142/#138/#148 창 이동, #128/#149/#155/#158 파일 접근, #156 확대경, #157 Wi-Fi, #123 모션. 기존 PR을 덮어쓰거나 동일 동작을 다시 구현하지 않는다. Draft, CI 미실행, 실제 장치 검증 미완료를 별도로 기록한다.

## 4. 구현 파이프라인

| 단계 | 묶음 | 선행 조건 / 완료 기준 |
| --- | --- | --- |
| A | OS-09 읽기 전용 MVP, OS-08 복구, OS-07 표시 | 독립 앱·capability, 기존 위젯 재사용; 장애 시 원본 보존, 사생활 보호 |
| B | OS-01 설정, OS-10/25/28/29/32/34 | adapter/권한/실제 관측, 화면 설정 원복 검증 |
| C | OS-02/03/06/04/05 | 실제 배포판 패키지/서명/복구 검증; 인증 주체는 호스트 |
| D | OS-13/11/12/14/15/16/17/18/19/20/21/22/23/24 | 안전한 파일 작업 및 portal, app ID 수명, 기존 PR 통합 |
| E | OS-37~46, OS-26/27/30/31/33/35/36 | 물리 터치·펜·배율·IME·GPU/출력별 검증 |
| F | OS-47~60 | 명시 동의·API 버전·격리·사용자 중단 |

설계 원칙: QML UI는 MallowKit/공용 토큰, 서비스는 기존 Rust daemon 및 Python adapter 경계를 재사용. 새 IPC는 버전·capability·owner/epoch·요청 ID·timeout·결과 재조회·비밀 제거를 정의한다. systemd, logind, NetworkManager, BlueZ, UPower, PipeWire, UDisks, portal, PackageKit, Flatpak, CUPS 등은 배포판에서 제공하는 기존 서비스를 사용한다.

## 5. 첫 구현: OS-09 프로세스 관리(읽기 전용)

사용자 스토리: 느려진 컴퓨터에서 현재 내 계정이 실행한 프로세스와 메모리 사용을 확인하고 이름/PID로 찾는다. MVP는 독립 MallowKit 앱이며 시스템 총량 위젯과 구분한다.

- 입력: Linux /proc의 사용자 소유 프로세스 stat만 읽는다. 명령줄·환경 변수·파일 내용·다른 사용자 데이터·네트워크 전송·로그 저장 없음.
- 화면: 제목, 조회 상태, 이름/PID 검색, RSS 내림차순 목록, PID·프로세스 상태·RSS 표시, 수동 새로고침. 좁은 320px 창은 단일 열, 글자/모션/테마는 기존 MallowKit 사용.
- 안정성: PID 재사용 확인, 제한된 파일 읽기·항목 수, 종료/권한 거절/잘못된 데이터는 건너뜀. 스냅샷 실패와 빈 결과 구분. 조회는 명시적 실행/새로고침만.
- 제외: CPU/GPU 사용률·프로세스 트리·강제 종료·서비스 조작. CPU는 두 시점 관측 및 세대 검증, GPU는 드라이버 지원, 종료는 pidfd 또는 안전한 ID 재검증 및 확인이 선행되어야 한다.
- 검증: fixture에서 이름 괄호/공백, RSS 단위, 다른 UID/사라진 프로세스·잘못된 stat, 정렬/한도, 검색, 실패 경로. 실제 Linux 조회는 읽기 전용; Qt offscreen에서 320px, 검색/새로고침, 접근성·경고 검사. 실기기/장시간 성능은 별도.

## 6. 공통 출시 게이트

- 기존 PR 병합 후 전체 CI 재실행, fixture·offscreen·실제 Wayland/물리 검증을 구분한다.
- 100/125/150/200% 배율 및 320px, 한국어/영어·IME·키보드·터치, 48px 주요 조작, reduced motion/고대비.
- 로그아웃·잠금·절전·복귀·컴포지터 재연결·서비스 소유권 변경, 외부 도구 변경, 파일 권한/저장 실패.
- Fedora/Arch/Ubuntu 계열 지원 범위 결정 후 패키지·설치·갱신·제거 및 복구. 서명/권한 정책은 배포판에 위임.
- 실제 성능, 보안/개인정보 위협 모델과 사용자 테스트를 기록한다. 기능이 구현되었다고 해서 실제 하드웨어 지원을 보장하지 않는다.

## 7. OS-09 후속 기획 및 구현: 프로세스별 CPU

- 사용자 스토리: 메모리만이 아니라 CPU를 점유하는 작업을 찾는다. CPU는 논리 코어 1개 기준 100%, 메모리와 별도 정렬.
- 수동 새로고침 시 기존 worker에서 약 350ms 간격으로 두 번 제한된 /proc stat 조회. 실제 각 프로세스 단조 시각 차이와 utime+stime 변화 사용. 같은 PID 및 시작 tick만 비교하며 신규 PID·재사용·카운터 역행·100ms 미만/5초 초과 간격은 미확인. PID/start tick 비교만으로 절대적 수명 보장(예: 동일 tick 재사용)을 할 수 없으며 종료 신호는 §8의 pidfd 검증 경로에서만 전달한다.
- 최대 4096 PID 검사, CPU/메모리 검색·정렬 후 최대 512개 표시. raw tick/start/time은 QML에 전달하지 않는다. 상시 자동 수집 및 새 권한 없음. CPU 값은 샘플 구간의 근사치이며 350ms는 짧은 변동을 놓칠 수 있다.
- 수용 기준: 0%, 100%, 멀티코어 250%, PID 재사용·신규 PID·역행·잘못된 시간, 필터 이전 표시 상한, 기존 RSS contract 보존. Qt 검색 및 두 정렬 버튼 검증, 실제 Wayland 검증 별도.
- 다음: GPU capability 조회, 실제 CPU 장시간/부하 측정, pidfd 기반 명시 확인 종료(시스템·자체/다른 UID 제외), OS-08 세션 복구. #159 전역 단축키 및 #161 파일 확장자 필터는 기존 PR과 중복 구현하지 않는다.

자동 갱신 후속: 기본 꺼짐, 명시적으로 켜면 창이 활성·표시 상태이고 진행 중 작업이 없을 때 2초 대기 후 샘플을 시작한다. 최소화/비활성/숨김/닫기에서는 반복 요청을 중단하며 오류 시 자동 갱신을 끈다. 이미 실행 중인 읽기는 완료될 수 있다. 설정을 디스크에 기록하지 않는다. Qt 검증은 수동 버튼·숨김 중 미조회·실패 시 중지와 상태 표시를 확인한다.

## 8. OS-09 후속 기획: 상세 정보 및 명시적 종료 요청

- 부모 PID·스레드 수: stat의 PPID/num_threads 사용. 명령줄/환경 변수/파일 내용은 읽지 않는다. 프로세스 트리 시각화는 후속.
- 종료: 현재 스냅샷에서 명시적으로 고른 대상만, 선택 generation과 조회 결과를 대조. 검색·정렬·새 스냅샷에서 선택 폐기. MallowConfirmDialog의 취소 기본 포커스, 미저장 작업 경고, 명시적 확인.
- 일반 사용자 UID만. PID 1·자체/조상·종료 대기·알려진 핵심 서비스명 보호. pidfd open 후 UID 4개/시작 tick/이름/proc device·inode와 생존 재검증, 확인 시 다시 검증. 30초 만료·비활성/숨김/닫기/취소 시 handle 폐기. 신호는 pidfd SIGTERM 단 한 번, 전달/실제 종료 구분. 기존 자동 갱신은 확인 중 정지. 확인 실행 후 해당 대상의 identity를 폐기하고 새 조회 전 다시 요청하지 못한다.
- 제외 및 한계: root·미지원 pidfd에서 종료 차단, SIGKILL·PID 숫자 fallback·관리자 권한 상승·자동 재시도 없음. 알려진 이름은 보조 보호이며 모든 핵심 서비스 식별을 보장하지 않는다. 동일 프로세스 내 exec/credential 변경의 경쟁은 남는다. 프로세스 트리/GPU/런처 등록은 후속.
- 수용 기준: PID 재사용·UID/이름/inode 변경·권한 거부·이미 종료·취소·중복 확인·보호 PID에서 신호 전송 없음, 일반 사용자 테스트 전용 자식으로만 SIGTERM 확인. QML 확인/취소·갱신 경합 및 물리 세션 검증 별도.

검증 기록: 일반 사용자로 `python -B -m unittest discover -s apps/native/tests -p 'test_process*.py' -v` 실행, 19/19 통과. 테스트 전용 자식 프로세스의 pidfd SIGTERM과 종료 상태(-SIGTERM)를 확인했다. Qt 테스트는 추가했으나 로컬 Qt 런타임 부재로 미실행. 실제 Wayland 및 하드웨어 검증 미완료.

## 9. OS-09/OS-35 후속: 시스템 성능 및 GPU capability

- 목적: CPU/RAM 사용 추이와 GPU/VRAM 병목을 독립 앱에서 진단한다. 전체 CPU는 /proc/stat 첫 cpu 행의 두 시점 8개 카운터 변화(guest 중복 제외, idle+iowait 제외)로 0~100%, RAM은 MemTotal-MemAvailable 추정. 5초 초과 측정/카운터 역행/잘못된 값은 미확인.
- GPU: /sys/class/drm cardN 최대 16개, vendor/device ID. AMDGPU의 gpu_busy_percent 및 mem_info_vram_used/total만 사용. NVIDIA/Intel은 장치 발견만, 미지원/오류는 0%로 대체하지 않는다. GPU는 장치 전체 측정이며 프로세스별 GPU/온도/제어는 후속. 외부 실행 파일, 권한 상승, 쓰기 없음.
- UI: 기존 MallowKit 성능 대화상자, 좁은 화면 스크롤, CPU/RAM 최근 최대 60개 조회 순서 막대(시간축 아님), 5초 초과 간격에 공백 삽입, 명시적 새로 고침/기존 활성 창 자동 갱신만. 백그라운드·최소화 중 추가 수집 없음. 메모리에만 보관.
- 수용 기준: guest 중복 방지, 카운터 역행/0 delta, RAM 잘못된 단위/범위/누락, 다중 GPU 및 0%와 미지원 구분, VRAM 모순 값 거절, 조회 실패·GPU 개수/이력 상한·공백. Qt 성능 화면 열기/닫기, 320px 검증 추가. 실제 AMD/NVIDIA/Intel 실기와 cgroup/프로세스별 GPU는 후속.
- 참조: [Linux proc](https://docs.kernel.org/filesystems/proc.html), [AMDGPU sysfs](https://docs.kernel.org/gpu/amdgpu/driver-misc.html), [AMDGPU thermal](https://docs.kernel.org/gpu/amdgpu/thermal.html).
- 기존 PR 중 #166 설정 검색, #170 출력 변경은 신규 중복 구현하지 않는다. GPU/성능 화면은 #160에서 개발한다.

## 10. OS-09 후속: 부모·자식 프로세스 트리

- 목표: 백그라운드 자식 프로세스를 부모와 함께 파악하되 기존 평면 CPU/RAM 순위를 유지할 수 있다. 트리 보기 토글은 세션 내 상태만 사용한다.
- 같은 사용자 관측 목록의 PPID 및 양쪽 UID/시작 tick 검증. 부모가 없거나 시작 tick이 자식보다 늦거나 중복 PID·자기 참조인 경우 관계 제외. 순환은 가장 낮은 PID의 부모 관계를 끊어 결정적으로 처리. /proc은 원자적 스냅샷이 아니므로 관계 추정이며 종료 권한 근거가 아니다.
- 비재귀 순회, 부모 먼저·동일 부모의 자식 및 루트는 CPU/RAM 순. 검색 일치 항목 우선, 여유 표시 한도 내 가까운 조상 문맥을 보존. 최대 512행, 깊은 검색에서도 일치 항목 우선. 문맥 항목은 명시적으로 구분하고 UI와 host 양쪽에서 종료 금지. 보기 전환은 selection generation 갱신; 단일 PID의 기존 pidfd 확인만 허용, 그룹 종료 없음.
- MallowKit 토글 및 기존 ListView 사용. 320px 화면 대응 위해 들여쓰기 4단계 제한, 실제 깊이/자식 수/문맥은 접근성 이름에 포함. 전체 트리 표시(접기/펼치기는 후속). 트리의 자식 수는 관측 및 필터 범위 기준이며 512행 한도에 의해 일부 자식이 표시되지 않을 수 있다.
- 테스트: 정렬·검색 문맥·누락/다른 UID/시간 역전·순환·중복 PID·2000단계 트리 및 표시 제한. 기존 26개와 신규 8개를 일반 사용자로 실행해 34/34 통과, skip 0. Qt 보기 전환·이전 토큰/문맥 종료 거부 테스트 추가, 로컬 Qt 미설치로 미실행. 실기기 Wayland 검증 및 전체 CI 별도.

## 11. OS-09/OS-35 후속: 트리 접기·펼치기와 GPU 백엔드

- 가지별 접기·펼치기와 모두 펼치기. 접힘은 UID/PID/start tick/device/inode/name이 동일한 identity에만 유지, 새 스냅샷에서 폐기된 identity 제거. 검색 중에는 접힘을 무시하며 검색 문맥 종료 금지 유지. 가지 변경은 selection generation 갱신, 화면에 없는 프로세스 종료 거부. 영구 저장·그룹 신호 없음.
- NVIDIA DRM/드라이버 확인 후 명시적 상세 1회 조회에서만 시스템 /usr/bin/nvidia-smi 실행. root 소유·group/other 쓰기 불가 정규 파일, 고정 argv·환경·no shell, 1.5초 읽기 기한과 8192B 상한. PCI BDF 결합, 중복/범위 오류/MIG 미지원/N/A 거절, VRAM MiB→bytes. 일반 갱신은 실행하지 않으며 직전 NVIDIA 수치를 유지하지 않음. GPU 절전 해제 가능성 안내; 커널의 중단 불가 I/O까지 시간 상한을 보장하지는 않음. Intel i915/xe는 GT0 실제 클럭만 별도 표시. 사용률·VRAM으로 환산하지 않는다.
- 참고: https://docs.nvidia.com/deploy/nvidia-smi/ 및 https://docs.kernel.org/gpu/xe/xe_gt_freq.html ; i915 gt_act_freq_mhz/rps_act_freq_mhz는 kernel sysfs. Intel 엔진 PMU 및 VRAM adapter는 후속, 실제 드라이버 및 다중 GPU 실기 검증 필요.
- 검증: 일반 사용자 프로세스 suite 41/41 통과, 신규 7개(PCI 정규화, 중복/N/A, 명시 호출, Intel 실제 클럭, 바이너리 부재, 검색 중 펼침, identity 변경). Qt 가지 버튼 회귀 추가, 로컬 Qt 미설치로 미실행.

## 12. OS-09 후속: 런처 등록 및 신규 독립 프로필 단축키

- 목표: 명령어를 매번 입력하지 않고 시스템 앱 검색이나 Ctrl+Shift+Esc로 작업 관리자에 진입. 앱 자체 설치/의존성 배포와 구분한다.
- 등록: 명시적 register/status/remove CLI, XDG_DATA_HOME/applications의 org.marshmallow.processes.desktop, 고정 Python -E -s -B -m apps.native processes, Path=소스 체크아웃, TryExec/한국어 이름/키워드/기존 표준 아이콘. 안정된 절대 ASCII 경로 요구. venv의 실행 경로 보존, 설치 중 자동 등록 없음. 사용자 데이터/MIME/기본 앱 변경 없음.
- 소유권: 사용자 소유 applications 디렉터리, no-follow, dirfd, flock, 원자적 no-replace hardlink 게시, 내용·파일 identity 검증. 수정 파일/다른 체크아웃/심볼릭 링크는 보존. 동일 UID 외부 수정과의 완전한 원자적 unlink는 보장하지 않음. root CLI 거절. 제거 후 사용자 데이터는 그대로.
- 단축키: 신규 프로필에만 --task-manager-python 명시 시 고정 Ctrl+Shift+Escape. 기존 SAFE_PATH 검증 및 task-manager.sh 생성, 5개 설정 형식(4개 backend) 및 KWin 거절. #159의 Super/Super+Ctrl 사용자 키맵과 별개이며 병합 시 재검토. 기존 프로필 변경, 런타임 키 입력 감청, 자동 실행 없음.
- 검증: 일반 사용자 launcher 테스트 7/7, 기존 프로세스 suite 41/41 통과. desktop entry 및 파일 lifecycle/충돌/symlink/XDG 테스트. 프로필 생성 5개 형식·기본 미등록·KWin/실행 파일 누락 사전 거절 테스트 추가, 전체 저장소 및 실제 런처 인덱싱/Qt/컴포지터 검증은 미완료. 현재 배포 번들에는 native 앱이 없어 소스+venv 필요. 별도의 패키징/실기 검증 후 출시.

## 13. OS-09/OS-35 후속: 선택 프로세스 DRM GPU 상세

- 목적: Intel i915/Xe 및 AMDGPU의 선택한 프로세스가 보유한 DRM 클라이언트 엔진과 상주 메모리 region을 진단한다. 장치 전체나 프로세스 독점값으로 표현하지 않는다. NVIDIA per-process 및 Intel 장치 전체 사용률/VRAM 총량은 별도 후속.
- 입력: 명시적 선택 generation과 표시 대상 확인, 검색 문맥 제외. worker에서 동일 사용자 UID/PID/start tick/device/inode/name 검증을 스캔 전후 실시; 실제·유효·저장·파일시스템 UID 일치. 일반 사용자만. /proc/PID/fdinfo를 dirfd/no-follow로 읽고 실제 FD 대상 파일·명령줄·환경은 열지 않는다. 256 FD, 32 client, 16KiB/file, 스캔 0.75초 확인 경계, 350ms 간격. 커널 I/O 자체 hard deadline 보장 없음.
- DRM driver/PCI BDF/client-id 기준 중복 FD 제거, 두 관측 사이 FD 번호 교집합도 확인. i915/AMD busy ns/(elapsed ns×capacity), Xe delta busy cycles/(delta total cycles×capacity). 음수·역행·누락·0 분모·100% 초과는 미확인. client ID/FD 재사용 가능성이 있어 절대적 수명 증명은 아님. resident bytes/KiB/MiB, AMD legacy alias는 명시 resident 우선. 공유 클라이언트/버퍼는 합산하지 않고 관측값만 표시. 내부 client ID/FD 번호/raw counters를 QML로 전달하지 않는다.
- UI: 선택 프로세스 GPU 상세 버튼, 성능 화면에 클라이언트별 PCI/driver/엔진/region. 명시적 조회 시 자동 갱신 끔, 일반 갱신에서 결과 제거. 일부/빈/불가 구분, root 및 stale token 차단. 영구 기록 없음.
- 검증: 신규 7개 fixture 테스트 및 기존 48개(프로세스 41+런처 7), 일반 사용자 총 55/55 통과. Qt host token/표시/갱신 초기화 회귀 추가, 로컬 PySide6 부재로 미실행. 실제 GPU 및 전체 CI 별도.
- 참고: https://docs.kernel.org/gpu/drm-usage-stats.html 및 https://docs.kernel.org/gpu/xe/xe-drm-usage-stats.html .

## 14. OS-09/OS-35 후속: 선택 프로세스 NVIDIA pmon 상세

- 명시적인 NVIDIA 별도 버튼: 기존 DRM 상세/일반 자동 갱신에는 외부 명령 없음. GPU 장치 발견 및 동일 UID/선택 generation/표시 행 검증 후 단일 worker에서 실행. 기존 읽기 전용 고정 바이너리/환경, 명령당 1.5초 읽기 기한 및 8192B 출력 상한 재사용. 초기 PID 네임스페이스 inode 및 /proc/self 일치 확인, PID identity 검증 전후. 다른 namespace는 fail closed. 커널 I/O나 표본 역사에 대한 절대적인 시간/수명 보증 없음.
- nvidia-smi --query-gpu=index,pci.bus_id,uuid의 고유 매핑 전후 일치 필수. pmon -s um -c 1 헤더/단위 기반 열 파싱. 선택 PID만 출력하며 다른 프로세스의 이름·PID·수치 및 GPU UUID는 폐기. 최대 16개 장치, 중복/형식 오류/매핑 변경/권한/미지원은 미확인. SM·memory interface·encode/decode 및 선택적 JPEG/OFA 수치 파싱, framebuffer MB/MiB 원래 단위 보존. 0과 미확인, 미관측을 구분하며 memory interface 사용률은 VRAM 점유율 아님.
- 기존 AMD/Intel DRM 클라이언트 카드와 구분된 NVIDIA 카드. 일반 갱신 시 상세 제거. PCI 표기 및 드라이버 유형, SM/메모리 인터페이스/인코딩/디코딩/프레임버퍼 표시. JPEG/OFA는 백엔드에만 보관. 실기 검증 후 확장.
- 검증: 구현 전 import 실패, 일반 사용자 프로세스 suite 55/55 + 런처 7/7 총 62/62 통과. 신규 7개는 파싱/열 순서/미확인/중복/매핑 변경/선택 외 데이터 제외/namespace/identity/명령 실패 검증. Qt 명시 호출/일반 조회 미호출/초기화 테스트 추가, 로컬 Qt 부재로 미실행. 실제 NVIDIA/Wayland 검증 별도.
- 참고: https://docs.nvidia.com/deploy/nvidia-smi/ (Process Monitoring), https://lists.openwall.net/netdev/2025/06/06/48 (Linux root namespace inode).

## 15. OS-09/OS-35 후속: Intel 장치 전체 엔진 및 전용 VRAM

- 명시적 Intel 상세 1회 조회, 기존 worker 사용. 최대 Intel 4장치/장치당 32엔진/8192B DRM query, Linux 64-bit x86_64/aarch64. 일반 갱신은 PMU/DRM 상세 미호출. 별도 외부 프로그램/권한 상승/커널 설정 변경 없음. 장치 PCI·vendor·driver·sysfs dev 및 character device 일치 검증, no-follow, 마지막 장치 재검증.
- i915의 sysfs *-busy/ns PMU와 Xe engine topology DRM query 및 검증된 config format. Xe active/total을 같은 perf group으로 관측, 350ms 표본. 시간 running/enabled 불일치·counter 역행·분모 0·범위 오류는 미확인. 물리 엔진별 %만 표시, 임의 합산 없음. 커널 I/O hard deadline은 보장하지 않음.
- DRM_IOCTL_I915_QUERY MEMORY_REGIONS 및 DRM_IOCTL_XE_DEVICE_QUERY MEM_REGIONS, 크기/개수/region 중복 검증, 로컬 전용 VRAM 용량 및 비영 사용량. i915 unallocated==total 또는 Xe used==0은 권한 masking과 실제 유휴를 구분할 수 없어 사용량 미확인. 통합 GPU의 공유 RAM 제외. 실제 권한으로 조회하며 권한 변경 없음.
- 검증: 신규 9개 fixture/mock 테스트 및 이전 62개, 총 71/71 일반 사용자 통과. 로컬 C DRM 헤더 ABI ioctl/크기 일치 확인(64-bit x86). Qt 회귀 추가 미실행. 실기 및 커널별 PMU/DRM 권한 검증 후 정식 지원 판단.
- 참고: https://docs.kernel.org/gpu/driver-uapi.html ; https://kernel.googlesource.com/pub/scm/linux/kernel/git/torvalds/linux/+/c7decec2f2d2ab0366567f9e30c0e1418cece43f/drivers/gpu/drm/xe/xe_pmu.c ; https://lore-kernel.gnuweeb.org/intel-xe/174041400920.1650351.15152944628977682911@b555e5b46a47/t/ .

## 16. OS-09 후속: 독립 설치 번들 및 런처 수명주기

- 독립 번들의 Python/QML/JS/qmldir/README 및 source/design.json을 기존 설치 manifest에 추가, 필수 작업 관리자 모듈 확인, 일반 파일·디렉터리만 선택하고 QML 심볼릭 링크 거절, 테스트/캐시 제외. Plasma payload 기존 유지. 설치/업데이트 전 native source 누락 사전 확인.
- 선택 --standalone --task-manager로 XDG applications의 기존 desktop ID를 별도 receipt unit으로 관리. 고정 /usr/bin/python3 및 설치 번들 Path, 관리 마커로 수동 등록과 구별. 기존 설치 트랜잭션·복구·drift 보존 경로 재사용. 수동/수정 파일 자동 덮어쓰기·삭제 없음. 기본 설치는 메뉴 변경 없음. 시스템 Qt 의존성은 배포판별 별도 준비(자동 pip/권한 상승 없음), 기존 ASCII path 제한. 이전 프로필 단축키 자동 이관 없음.
- 설치 번들 밖 안정된 base directory의 비차단 flock으로 실행 중인 네이티브 앱(shared)과 설치 적용(exclusive)을 상호 배제. 일반 소스 실행은 영향 없음. 모든 프로세스의 강제 종료·외부 실행 경로의 임의 제어는 하지 않음. 협력 잠금이며 외부 수동 파일 변경까지 차단하지 않는다.
- 검증: 로컬 일반 사용자 신규 7개 fixture 테스트 실행 통과(선택/누락/symlink/등록 문자열/잠금). 기존 설치 lifecycle에 기본 설치, opt-in, 업데이트, 삭제, drift 및 충돌, 앱 잠금, 누락 사전 거절 회귀 4건 추가; 전체 저장소 checkout/Qt 불가로 로컬 통합 실행 미완료. 실제 배포판 PySide6 설치·앱 보관함/Wayland 테스트 및 CI 확인이 release gate.

## 17. OS-09 후속: 배포 안정성 및 설치된 Qt 런타임 검증

- 작업 관리자 공통 Kit 필수 파일 명시, 누락 시 설치 전 거부. 설치 디렉터리 lstat의 유형 및 device/inode를 잠금 전후 대조, 없거나 교체된 경우 실행 실패. 모듈 진입 이후 core/Qt 로드는 공유 잠금 안에서 실행. 설치 프로세스와 완전한 초기 import 원자성을 보장하지는 않음.
- 창 닫기에서 worker 취소 요청 후 앱 이벤트 루프 종료 시 남은 worker 완료를 기다려 bundle guard 수명 보존. 강제 종료/커널 I/O deadline 없음. QML load 실패 경로도 host 정리 수행.
- --check-runtime(작업 관리자 전용)으로 실제 QML 로드 및 warning 확인 후 종료, Qt import 실패 진단. 실제 standalone sources/copy_payload로 구성한 임시 설치 번들에서 Qt CI interpreter로 subprocess 실행, exclusive lock 차단 및 내용/권한 불변 검증. 실제 설치 메뉴와 Wayland 검증은 별도.
- 검증: 로컬 일반 사용자 신규 3개 실패 재현 후 10/10 PASS. Qt worker drain 및 설치된 번들 smoke는 신규 CI 테스트로 추가, 로컬 PySide6/전체 checkout 부재로 미실행. 기존 설치 통합 테스트/CI 결과는 아직 확인되지 않음.

## 18. OS-08 1단계: 반복 시작 실패 차단 및 진단 전용 안전 모드

- 목표: 기존 session_supervisor(컴포지터 수명)·데몬 backoff·doctor·설정 rescue와 중복 없이 독립 셸의 초기 반복 종료를 제한. 기준 main 471424f0, 기존 열린 PR #268~275의 모션/외형/프로세스 탐색/캡처와 범위 분리.
- 기본 정책: 사용자 소유 Wayland socket device/inode/ctime의 해시 단위, 30초 이내 비정상 종료 3회/120초. 정상/의도적 신호/장기 실행은 연속 실패 해제, 오래된 기록 제외. 일반 --run 거절 76, 중복 실행 75, --retry 1회 수동 재시도. 자동 재실행/자동 설정 초기화 없음.
- --recovery-status 읽기 전용 ready/blocked/active, active count null. --safe-mode는 기존 doctor의 TTY 가능 진단 전용; 그래픽 복구 셸/잠금 해제 아님. --check/--probe 유지.
- XDG_RUNTIME_DIR 사용자 소유 및 private, 디렉터리 FD/no-follow/비차단 flock, 최대 1KiB state 및 monotonic timestamp 3개, fsync+원자 교체, 손상 기록 보존. 자식 직접 소유 및 SIGTERM 전달만, SIGKILL 없음. 외부 명령 임의 인자/창·사용자 설정·로그 수집 없음.
- 검증: 로컬 일반 사용자 guard 8/8 + launcher integration 2/2, 총 10/10 PASS, standalone start.sh sh -n. 기존 launcher fixture를 실제 Python 및 private runtime에 맞게 수정. 실제 Quickshell/Wayland 및 전체 CI 미실행.
- 제한: 같은 Wayland 소켓 생존 기간의 초기 종료 관측; 진입점 이전 preflight, guard 자체 SIGKILL, compositor 재생성, 직접 우회 실행은 보호 범위 밖. 다음 단계: 최소 그래픽 복구 화면(인증 우회 없음), 명시적 설정 snapshot/복원, 업데이트 상태와 복구 경로 연결, 실제 Wayland 검증.

## 19. OS-08 2단계: 최소 그래픽 복구 화면

- 정상 셸과 분리된 PySide6 Qt Quick 일반 Wayland 창. 기존 Strawberry seed와 디자인 치수만 고정 사용, 사용자 설정/테마/공통 Kit/셰이더/Quickshell/Rust 데몬 미사용, 소프트웨어 렌더링. 정상 컴포지터 및 Qt Wayland 필요. 인증/잠금/권한 정책 유지. --recovery-ui 명시 실행, --safe-mode TTY 유지.
- 기존 start guard 기반 현재 소켓 동일성 및 상태를 읽기 전용 조회, 2초 refresh, active/unavailable 재시도 차단. 확인 체크와 명시적 버튼 이후에만 UI 종료 및 기존 --retry 실행, 직전 재확인, 중복 요청 차단. 설치 번들 공유 잠금, 자동 설정 변경/재실행 없음.
- 기존 doctor --json 단일 비동기 QProcess, 15초 watchdog/64KiB 표시 데이터/64개 검사 상한, 필수 실패도 유효 진단으로 처리, schema/exit code 검증, plain text. 결과 기록 없음. 진단 종료 후 UI 닫을 수 있음. 자식 doctor만 종료하며 하위 시스템 I/O/프로세스 전체 종료 기한 보장은 없음.
- 검증: 로컬 일반 사용자 모델 RED import 실패 후 8/8, 실제 런처+Unix socket 대역 기존 2개 및 신규 1개 3/3, 총 11/11. sh -n 통과. 실제 Qt offscreen 입력/진단/재시도 회귀 추가, Qt 미설치로 미실행. 실 Wayland 및 전체 CI는 release gate.
- 후속: 명시적 설정 snapshot/선택 복원, 업데이트 진단/롤백 연결, 복구 센터 통합. 자동 전환 및 compositor 고장 자체 복구는 이번 범위 외.

## 20. OS-08 3단계: 수동 설정 스냅샷 및 선택적 복원 CLI

- 기존 SettingsSchema.rescueHelper의 자동 .last-good/손상 격리 및 전체 복원 유지. 별도 offline settings_snapshots.py의 create/list/preview/restore, schemaVersion 5 정확 일치, 4MiB/32개 상한, 파일 0600/폴더 0700. 스냅샷은 전체 원본이며 개인 메모 등이 포함될 수 있어 로컬 보관만; 자동 삭제/전송 없음.
- 3개 명시적 허용 그룹(appearance 5, accessibility 3, graphics 5 필드), 타입/범위/enum 검증. 누락 필드 유지, 메모/할 일/잠금/전원/알림 및 미지 필드 미변경. JSON duplicate/nonfinite/새 schema 거절, 미선택 값의 수치 정밀도 손실 시 거절. 파일 포맷은 재직렬화됨. 손상 원본 자체의 선택 복원 미지원.
- preview: 필드 이름+SHA256 토큰(현재/스냅샷 바이트, ID, 선택 그룹), restore: 동일 토큰 및 --apply 필수. 적용 전 원본 바이트의 추가 스냅샷, fsync, 재확인, 원자 replace. 백업 실패/오래된 미리보기 거절; 변경 없음은 무작업. 고정 경로/ID/no-follow, 소유권 및 권한 검사. list는 파일 적격성만 표시.
- 동일 XDG_RUNTIME_DIR의 guarded run/retry 공유 잠금과 스냅샷 변경 배타 잠금, 같은 UID qs/quickshell comm 최선 검사. 기존/직접 실행/외부 쓰기 경쟁은 완전 차단 불가, 사용자 셸 전체 종료 전제. 런타임 루트 및 설정 경로는 동일 사용자의 실제 경로 사용.
- 검증: 로컬 일반 사용자 RED 모듈 없음 확인 후 신규 12/12 + 시작 guard 8/8 + 기존 launcher 3/3 = 23/23 PASS. 실제 CLI, 잠금 양방향, 원본 보존, 토큰 경합, symlink, 용량 및 수치 정밀도 회귀. CI 등록. 실제 세션 전체 및 Qt 검증은 미실행.
- 후속: 그래픽 복구 창에 명시적 미리보기·선택 복원 UI, 업데이트 실패 진단/롤백 연동, 복구 센터 및 실기 검증. 현재 단계는 CLI만 제공.

## 21. OS-08 3단계 후속: 그래픽 스냅샷 관리 및 선택 복원

- 독립 복구 창의 접을 수 있는 설정 스냅샷 영역, 날짜/짧은 ID 목록과 파일 적격성, 생성, 명시적 시점 및 그룹 선택, 변경 필드 한국어 이름만 미리보기. 기존 Store API 단일 구현 재사용, 토큰/설정값은 Python 내부 유지. 48px 주요 조작 영역, 고정 emergency palette 유지.
- 사용자 확인 후 단일 사용 토큰으로 적용; 선택/그룹/목록/세션 변화 또는 진단 시작 시 계획 무효화. 비정상 세션·동시 작업·무변경 계획 적용 차단. preview 작업 중 관찰한 세션 변화도 epoch로 검증. 실행 직전 상태 재확인과 기존 Store의 잠금/원본 비교/백업을 그대로 적용. 자동 재시작 없음.
- 단일 worker와 Qt timer의 비동기 결과 전달, 진단/재시작과 상호 배제, 파일 작업 중 창 닫기 제한, 종료 시 worker drain. 작업 실패가 적용 전/후인지 확정하지 못하면 결과 미확인으로 안내. 자동 목록 재조회 없이 명시적으로 다시 불러옴. 커널 I/O hard deadline 및 외부 동시 쓰기 완전 차단 없음.
- 검증: 모델 RED import 실패 → 신규 6/6 + Store 12/12 + start guard 8/8 + launcher 3/3 = 29/29 일반 사용자 PASS. Qt 실제 컨트롤·키보드·복원·상태 무효화 회귀 2개 추가, 로컬 PySide6 부재로 미실행. 기존 #300에서 이어서 구현, 실제 Wayland/CI 확인 필요.
- 후속: 업데이트 실패 진단 및 롤백 연결, 복구 센터 통합 및 실기 검증.

## 22. OS-08 6단계: 복구 센터 업데이트 진단 연결

- #321의 업데이트 진단 패널 및 installer backend가 모두 설치되었을 때만 기존 독립 복구 창에서 동적으로 로드. 아직 설치되지 않은 버전에서도 기존 시작 보호·환경 진단·스냅샷 관리가 정상 동작하도록 필수 의존성으로 추가하지 않음. #300과 #321의 파일 소유 범위를 분리.
- 한 창에서 환경 점검, 설정 보관/선택 복원, 업데이트 진단, 일반 셸 수동 재시도 제공. 업데이트 진단 중 기존 환경 점검/설정 작업/재시도 버튼을 비활성화하고 이전 설정 미리보기 무효화. 종료 시 조회 전용 자식 정리. #321 패널은 실행 중인 설치 번들에 적용하지 않으며 외부 배포 폴더의 읽기 전용 미리보기 명령만 제공.
- 검증: 신규 상태 모델 6/6 및 기존 rollback 8/8 + snapshot/UI/guard/launcher 29/29 재실행, 합계 43/43 일반 사용자 PASS. 모델은 #321 소유. 양쪽 설치 여부에 따른 실제 QML loader 회귀 및 #321 정상/실패/timeout Qt 테스트 추가. 로컬 PySide6 부재로 미실행. 두 PR 병합 후 통합 CI 및 실제 Wayland 확인 필요.
- 후속: 전체 설치 트랜잭션 통합/실제 Wayland 검증, 복구 기능의 독립 배포 및 시작 실패 안내 개선. 그래픽 직접 롤백과 OS 패키지 자동 롤백은 범위 밖.



### 내 파일 저장 공간에서 정리할 폴더로 이동

제어 센터의 기기 정보 → 내 파일 저장 공간에서 수동 조회하면 기존 사용 가능/전체 용량과 함께 비율 막대와 사용 가능 비율을 표시합니다. 전체에서 사용 가능한 공간을 제외한 부분은 사용 중인 블록뿐 아니라 예약된 공간도 포함할 수 있어 단순 사용량으로 표시하지 않습니다. 사용 가능 공간이 1 GB 미만이거나 전체의 5% 이하이면 안내합니다. 알 수 없는 용량은 막대를 숨깁니다.

폴더별 용량 결과의 **폴더 열기**는 관측한 홈의 바로 아래 폴더(홈 직접 파일 그룹은 홈 자체)를 기존 파일 관리자에서 엽니다. 홈/디렉터리의 식별 정보를 해시한 토큰을 다시 검증하며 경로 변경·링크·다른 파일시스템·유효하지 않은 이름을 거절합니다. 파일 본문 읽기·삭제·자동 정리·권한 상승은 하지 않습니다. 분석 및 열기는 명시적 조작으로만 시작합니다. 경로 재검증과 외부 파일 관리자가 실제 열기 사이의 경쟁을 원자적으로 막지는 못하며, 성공은 열기 요청 전달만을 뜻합니다. 패널을 닫으면 이전 응답을 버리지만 이미 전달된 열기 요청은 취소되지 않습니다.


### 즐겨찾기 폴더 내부 검색 (OS-11 제한형 MVP)

제어 센터 → 즐겨찾기 폴더에서 등록한 폴더의 **폴더 검색**을 누르고 파일·폴더 이름을 입력한 뒤 검색합니다. 최근 파일 기록에 없는 항목도 하위 폴더에서 찾을 수 있습니다. 최근 파일 검색의 NFKC·대소문자 무시 및 한글 초성 매칭을 재사용합니다. 이름 전체 일치, 확장자를 뺀 이름 일치, 접두어, 이름 내 모든 검색어, 선택한 루트 아래의 상대 경로 일치, 초성 일치 순으로 우선하며 같은 단계에서는 정규화한 이름과 실제 경로 순으로 정렬합니다. `ㅋㄹㅌㅁㄷ`는 캐릭터 모델처럼 한글 이름을 찾고, `Assets 모델`처럼 상대 상위 폴더명과 파일명을 함께 사용할 수 있습니다. `ext:blend` 또는 `ext:.blend`는 마지막 확장자가 정확히 일치하는 파일만 찾으며, `Assets ㅋㄹㅌㅁㄷ ext:blend`처럼 조합할 수 있습니다. 확장자 조건은 ASCII 영숫자로 시작하는 최대 16자의 영숫자·밑줄·더하기·하이픈 한 개만 허용하며, 조건만 입력해도 검색할 수 있습니다. 폴더 자체는 확장자 필터에서 제외되지만 하위 탐색은 유지합니다. 선택한 루트 자체와 그 바깥의 상위 경로, 파일 내용은 검색하지 않습니다.

검색은 명시적인 요청으로만 시작하며 백그라운드 색인이나 별도 저장소를 만들지 않습니다. 숨김 항목·심볼릭 링크·특수 파일을 제외하며 다른 장치 번호의 파일 시스템을 건너지 않습니다. 최대 4,096개 디렉터리 항목을 확인하고 하위 디렉터리 16단계까지, 최대 40개 결과를 표시합니다. 탐색 및 표시 한도나 접근 실패는 안내합니다. 제한에 도달하면 전체 파일을 검색했다는 뜻이 아니므로 결과가 없더라도 파일이 없다고 단정하지 않습니다.

폴더 결과는 해당 폴더, 파일 결과는 포함 폴더를 기존 기본 파일 관리자에 엽니다. 파일을 실행하지 않으며 경로 복사는 사용자가 누를 때만 수행합니다. 폴더 열기 전 범위·경로·종류를 다시 확인하고, 검색어 변경/닫기/즐겨찾기 해제 이후의 응답을 버립니다. 조회·재검증은 파일 시스템의 동시 변경에 대한 원자적 스냅샷이 아니며 실제 파일 관리자에서 경로를 열기 전까지의 변경 가능성은 남습니다. 검색 결과에서 **미리보기**를 누르면 최근 파일 기록에 없는 파일도 선택한 즐겨찾기 폴더 안에서 읽기 전용으로 확인할 수 있습니다. 텍스트(TXT/MD/CSV/LOG)의 최대 8KiB 입력·2,048문자·24줄(카드 표시는 최대 16줄), PNG/JPEG/WebP 이미지 및 PDF 첫 페이지를 기존 최근 파일 미리보기 엔진으로 처리합니다. 이미지/PDF 입력 16MiB, 이미지 1,200만 픽셀, 축소 결과 최대 320px/512KiB, PDF 변환 3초 제한을 적용합니다(Pillow·Poppler는 선택 의존성). 숨김 경로, 링크, 특수·실행 가능 파일 및 다른 장치 번호는 거부하며, 선택한 루트와 부모 경로 및 파일 상태를 처리 전후 확인합니다. 파일이나 부모가 바뀌면 결과를 표시하지 않습니다. 미리보기는 한 번에 하나만 열리며 검색어 변경·검색 닫기·즐겨찾기 해제·카드 닫기에서 지웁니다. 자동 읽기, 기록/캐시 저장, 파일 실행은 하지 않습니다. 경로 검증은 읽기 중 변경을 감지하는 방식이며 동시 변경에 대한 원자적 스냅샷이나 완전한 샌드박스를 제공하지 않습니다.

이 기능은 전체 디스크 색인이나 파일 내용 검색, 직접 파일 이동·삭제를 대체하지 않습니다.


### 입력 장치 문제 해결: 로컬 키보드·마우스 테스트

제어 센터 → 기기 정보와 문제 해결 → 키보드·마우스 테스트에서 명시적으로 시작한 뒤, 고정된 키(A, 방향키, Space, Enter, Backspace, Shift/Ctrl/Alt 키; 조합 입력 검사는 제외)와 왼쪽/오른쪽/가운데 클릭, 네 방향 스크롤이 테스트 영역에 전달되는지 확인합니다. 확인 여부와 현재 눌린 고정 키만 메모리에 보관하며 문자 입력값·시간·입력 순서 로그·장치 ID를 저장하거나 외부로 보내지 않습니다. 실제 장치별 진단이나 원시 libinput 조회가 아니므로 미확인은 고장으로 판정하지 않습니다. 키보드 포커스가 벗어나면 눌림 상태를 해제하고, Tab/Esc 및 다른 단축키는 가로채지 않습니다. 끝내기/접기/제어 센터 닫기에서 결과를 지웁니다. 터치패드가 픽셀 델타만 전달하는 경우도 처리합니다. 기존 디자인 컴포넌트 및 48px 터치 기준을 활용하며, 시스템 설정/키맵/권한/장치 연결은 바꾸지 않습니다. 독립 세션과 Plasma에서 로컬 Qt 이벤트로 동작하도록 구성했습니다. 실물 입력 장치와 컴포지터별 동작 검증은 별도입니다.
