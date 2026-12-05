# 런타임 상태·복구·데스크톱 연동 개선

## 기준과 범위

기준은 `main`의 `095f32a9ebf23babcae69caeac4f808edbeb8308`입니다. 다음 열린 PR의 설명과 실제 변경 내용을 확인한 뒤, 아직 적용되지 않은 동작을 개선했습니다.

| 기존 PR | 확인한 head | 기존 변경의 중심 |
| --- | --- | --- |
| [#1](https://github.com/choru06/Marshmallow/pull/1) | `5b21b5bdf4639931c21ca0b00f26159279d26394` | 비주얼·접근성, 검색·수식·메모, 알림 정책, 설치·입력 보안 |
| [#2](https://github.com/choru06/Marshmallow/pull/2) | `28bc2e639cf8262d0ba784d171192c3c8e06467e` | 개인화·프리셋·위젯·공유 타이머·아일랜드 |
| [#3](https://github.com/choru06/Marshmallow/pull/3) | `f6f431c1ca89783b42bec1281a4d5211ce99f9df` | 독·패널·앱 보관함·알림의 터치 제스처 |

이번 변경은 여러 화면의 상태 일관성, 창 복구, 외부 서비스 실패 처리, 앱 원본 아이콘을 다룹니다. 기존 세 PR을 병합하거나 그 기능을 복사한 통합본은 아닙니다.

## 달라지는 동작 24가지

| 번호 | 영역 | 변경과 사용자에게 주는 효과 |
| --- | --- | --- |
| 1 | 기기 상태 | `DeviceState` 하나가 모든 화면의 음량·밝기·무선 상태를 공유합니다. 같은 기기를 화면 수만큼 반복 조회하지 않습니다. |
| 2 | 조회 전환 | 가벼운 `glance` 조회 중 제어 센터를 열어도 전체 `status` 요청을 기억하고 이어서 실행합니다. 진행 중인 전체 조회는 여러 화면의 요청을 함께 충족합니다. |
| 3 | 응답 순서 | 장치 조작을 시작하면 이전 조회를 무효화합니다. 늦게 끝난 읽기가 최신 조작 결과를 덮지 않습니다. |
| 4 | 여러 화면의 조작 | 장치 쓰기는 한 번에 하나만 실행합니다. 다른 화면을 기다리는 음량 변경 뒤에 캡처를 눌러도 같은 화면의 요청 순서를 지킵니다. |
| 5 | 실행 결과 | `BridgeProcess`는 stdout 종료와 실제 프로세스 종료를 구분합니다. 정상 JSON을 출력했어도 비정상 종료한 명령은 성공으로 알리지 않습니다. 시작 실패와 45초 제한도 처리합니다. |
| 6 | 일시 실패 | 전체 bridge 요청 실패·잘못된 snapshot에서 마지막 정상 기기 상태를 유지하고 안내를 표시합니다. 다음 전체 조회가 성공하면 안내를 해제합니다. |
| 7 | 화면 제거 | 조작하던 화면이 사라져도 공유 쓰기 권한과 구독을 정리합니다. 다른 화면이 계속 조작할 수 있고 이전 응답은 무시합니다. |
| 8 | 부분 응답 | 기기 상태의 구조와 숫자를 검사합니다. `glance`는 Wi-Fi·방해 금지 필드만 갱신하여 전체 상태의 다른 필드를 오염시키지 않습니다. |
| 9 | 한 창 복원 | 나란히 놓은 두 창 중 하나를 닫아도 남은 창을 원래 위치와 크기로 복원할 수 있습니다. |
| 10 | 복원 조작 | 창 목록 조회만으로 창을 움직이지 않습니다. 한 창만 남으면 복원은 유지하고 자리 교환·비율 변경은 끕니다. |
| 11 | 불완전한 창 | 순간적으로 크기가 0이거나 크기 제한이 잘못된 창은 해당 행만 선택 불가로 표시합니다. 정상 창 목록은 계속 사용할 수 있습니다. |
| 12 | 배치 후 갱신 | 배치·교환·비율 변경·복원 뒤 목록을 다시 읽습니다. 오래된 칸 적합성 때문에 다음 창을 잘못 허용하거나 막지 않습니다. |
| 13 | 실제 배치 상태 | 실제로 관찰한 비율을 복구 기록과 칸 적합성 계산에 반영합니다. 배치 중 창 종료·복원 거부 때는 필요한 기록을 유지합니다. |
| 14 | 복구 기록 | 일반 파일·소유권·개인 접근 권한·1MiB 제한·UUID·구조·유한한 좌표를 검증합니다. 링크·FIFO·손상된 기록은 창을 움직이기 전에 거부하며 원본을 보존합니다. |
| 15 | 실행 앱 표시 | 활성·비활성 창의 AppId가 뒤늦게 정해지거나 바뀌면 독의 실행 표시와 활성 앱 이름을 갱신합니다. 창 제목은 읽지 않습니다. |
| 16 | 배터리 표시 | 탈착된 배터리와 NaN·Infinity 충전량을 표시하거나 0% 저전력 경고로 오인하지 않습니다. 실제 0%는 계속 정상 값입니다. |
| 17 | 전원 안내 | 외부 전원 연결을 “전원 연결”로 안내합니다. 완충·충전 제한 상태까지 “충전 중”이라고 표시하지 않습니다. |
| 18 | 창 목록 응답 | D-Bus 응답 외형과 창 행을 검사하고 중복 UUID를 제거합니다. 불완전한 한 행 때문에 다른 창을 잃지 않습니다. |
| 19 | 선택 기능 조회 | 단축키 서비스가 잘못된 값을 돌려줘도 다른 기능의 사용 가능 여부를 계속 읽습니다. 문자열 응답을 단축키 목록으로 오인해 실행하지 않습니다. |
| 20 | 알림 센터 탐색 | 손상된 플러그인 메타데이터, 시간 초과, 사라진 단축키에서 다음 후보로 복구합니다. 사용자 XDG 데이터 경로도 검색합니다. |
| 21 | 알림 오류 안내 | 위젯 ID·응답 구조를 검증하고 서비스 없음·위젯 준비 실패·통신 오류를 구분해 기존 UI 안내로 전달합니다. helper나 Plasma 재시작 실패를 성공으로 숨기지 않습니다. |
| 22 | 원본 아이콘 경로 | Desktop Entry의 공백·백슬래시·제어 문자 이스케이프와 지역별 `Icon[...]` 경로를 읽습니다. 앱이 제공한 원본 아이콘을 찾을 수 있습니다. |
| 23 | 아이콘 테마 구조 | `index.theme`의 디렉터리·배율을 따르고 사용자 오버라이드를 우선합니다. 이름에 크기가 없는 경로, HiDPI, 부분 설치와 불량 파일 격리를 지원합니다. |
| 24 | 실행 전 점검 | 새 공유 상태 파일과 기존 배치·창 상태·알림 모듈 누락을 셸 실행 전에 알립니다. 파일 대신 디렉터리가 있는 경우도 거부하며 선택형 글꼴 부재는 계속 허용합니다. |

## 설정 파일 복구: 백업 재확인

설정 파일이 손상되어 모양 설정 상단에 **설정 파일 복구**가 표시되면 백업 확인 중, 사용 가능한 백업을 찾지 못함, 확인 실패를 구분합니다. 확인 실패나 백업을 찾지 못한 경우 **백업 다시 확인**으로 기존 정상 백업을 다시 조회할 수 있습니다. 복원·격리 요청 중에는 중복 조작을 막습니다. 복원 helper가 성공을 반환해도 실제 파일을 다시 읽어 유효한 설정을 확인하기 전에는 설정 저장을 재개하지 않습니다. 재읽기 실패 시 원래 상태를 추측하지 않고 복구를 계속 안내합니다. 새로 시작은 기존처럼 명시적 확인을 거치며 기존 복구 파일 보존 규칙을 사용합니다.

## 상태 공유의 경계

페이지별 창 목록, 패널 UI, 포커스·Wayland 레이어는 화면마다 유지합니다. 기기 상태 조회와 기기 쓰기 조정만 셸 전체에서 공유합니다. 제어 센터나 모양 설정이 열려 있으면 4초 간격으로 전체 상태를 읽고, 모두 닫혀 있으면 60초 간격으로 상태 칩에 필요한 값만 읽습니다.

기기 쓰기의 응답은 전체 snapshot이므로 성공한 응답으로 대기 중인 조회도 충족합니다. 읽기 실패에서 마지막 상태를 보존하지만, 개별 CLI의 실패가 기존 `bridge.py` 계약에 따라 `null`로 반환되면 장치 부재와 구분할 수 없습니다. 실제 기기와 서비스의 재연결까지 완전히 보장한다는 의미는 아닙니다.

알림 서비스 전환은 helper·재시작 명령의 실패를 전파하도록 보완했습니다. 마지막 D-Bus 서비스 소유권 인계 완료를 확인하는 별도의 handshake를 추가한 것은 아닙니다.

## 자동 검증

새 검사는 Python 표준 라이브러리, Node.js, Qt 6.12.1 / PySide6를 사용합니다. 실제 Qt 검사에서는 생산 QML을 로드하고 외부 기기·프로세스·Plasma 모델만 대역으로 분리합니다.

| 명령 | 결과 |
| --- | --- |
| `python3 -B tests/test_bridge_protocol.py` | 13개 통과 |
| `python3 -B tests/test_pairing_state.py` | 11개 통과 |
| `node tests/test_pairing_recovery.js` | 13개 동작 검사 통과 |
| `python3 -B tests/test_desktop_integration.py` | 15개 통과 |
| `python3 -B tests/test_app_icons.py` | 12개 통과 |
| `python3 -B tests/test_window_state.py --require-runtime` | 실제 Qt 8개 통과 |
| `python3 -B tests/test_battery_state.py --require-runtime` | 실제 Qt 8개 통과 |
| `python3 -B tests/test_pairing_panel.py` | 실제 Qt 3개 통과 |
| `python3 -B tests/test_device_state.py` | 실제 Qt 12개 통과 |
| `python3 -B tests/test_bridge_process.py --require-runtime` | 실제 Qt 12개 통과 |
| `python3 -B tests/test_screen_actions.py` | 실제 Qt 5개 통과 |

새 검사 합계는 **112개**이며, 그중 실제 Qt 검사는 **48개**입니다. 새 Qt 검사에서는 경고가 발생하면 실패하도록 검사했습니다. 이 수에는 Qt 초기화·정리 호출을 추가로 세지 않았습니다. 하나의 테스트 안에서 여러 불량 입력을 검사하는 subtest 수와 개별 assertion 수는 더하지 않았습니다.

기존 검사도 확인했습니다.

- `python3 -B tests/verify.py`: 설치·제거·복구·생성물 등 15개 통과.
- `python3 -B tests/test_system_surfaces.py`: 2개 통과.
- `python3 source/build_design.py --check`: 생성물 일치.
- `sh -n companion-shell/start.sh`, `git diff --check`: 통과.
- 전체 생산 QML 43개를 Qt `qmlformat`으로 구문 확인.
- 선택형 전체 설치 → 같은 옵션으로 재설치 → 제거를 임시 사용자 프로필에서 확인. 새 `BridgeProcess.qml`·`DeviceState.qml` 포함 여부도 검사.
- 기존 `tests/shell_components.py`는 임시 PySide6 QtQuickTest 실행기를 연결해 9 passed / 0 failed / 0 skipped. 이 9건에는 초기화·정리 2건이 포함됩니다. main의 기존 fixture가 `timer.svg`를 복사하지 않아 발생한 이미지 경고 1건은 기록합니다. 새 상태 검사에서 발생한 경고는 아닙니다.
- `python3 -B tests/shell_smoke.py`: **Quickshell 실행기 `qs`가 없어 건너뜀**.

원본과의 대조도 수행했습니다. 활성 창 모니터의 같은 8개 검사 중 main 원본은 5개 실패했고 수정본은 모두 통과했습니다. 배터리 원본에서도 탈착과 비유한 값의 실패를 재현했습니다.

`.github/workflows/runtime-recovery.yml`에서 새 Python·JS·Qt 검사를 필수 실행합니다. Qt 런타임을 고정 버전으로 설치하며, 필요한 런타임이 없으면 새 검사는 성공으로 건너뛰지 않습니다. 기존 세 PR이 수정하는 workflow와 분리했습니다.

## 기존 PR과 함께 반영할 때

각 기존 PR head와 이번 변경을 main 기준으로 파일별 3-way 비교했습니다. 비교한 9개 파일 조합 중 #1의 `ScreenShell.qml`과 `Surface.qml`에 각각 한 곳의 텍스트 충돌이 있습니다. #1의 `bridge.py`·`start.sh`, #2의 `ScreenShell.qml`·`Surface.qml`·`shell.qml`, #3의 `ScreenShell.qml`·`Surface.qml`은 이 비교에서 자동 병합됐습니다. 세 PR을 한꺼번에 합친 최종 실행본을 검증한 것은 아닙니다.

1. **ScreenShell 대기열**: 이번 `runAction`의 실행 중·기존 대기열·공유 쓰기 조건을 유지합니다. 대기열에 넣는 부분은 #1의 `ActionQueue.append`와 한도 메시지를 사용하고 이번 `Qt.callLater(nextAction)`을 남깁니다. `nextAction`은 반드시 이번 `startAction(...)`을 호출해야 합니다. 이를 `runAction(...)`으로 되돌리면 남아 있는 대기열 뒤로 다시 넣게 됩니다.
2. **일반 JSON 응답**: #1의 `parse → ActionQueue.response`를 유지합니다. 새 `BridgeProcess`는 실제 프로세스 종료까지 검사하므로 단순 JSON 파싱 함수로 대체하지 않습니다.
3. **Surface 안내**: 이번 `actionMessage || settingsMessage || deviceMessage || ""`와 #1의 `textFormat: Text.PlainText`를 함께 유지합니다.
4. **시작 점검**: 각 PR의 추가 필수 파일과 이번 `DeviceState.qml`·`BridgeProcess.qml`·기존 모듈 목록을 모두 유지합니다.

#1의 동일 화면 슬라이더 값 합치기는 이번 출력 간 쓰기 직렬화와 별도 기능입니다. #2의 공유 타이머·개인화, #3의 제스처도 새 기기 상태 서비스와 분리되어 있습니다.

## 시스템 단축키와 입력 장치 설정

Plasma에서 설치된 시스템 단축키, 키보드(배열·반복), 마우스, 터치패드 설정을 제어 센터의 기기 정보와 문제 해결 → 기기 설정에서 열 수 있습니다. 앱 보관함에서 한글/영어 설정 이름이나 별칭을 검색하면 해당 버튼에 초점을 이동합니다. 검색으로 설정 프로그램을 직접 실행하거나 입력 장치 값을 변경하지 않습니다. 실제 설정 변경은 사용자가 버튼을 선택한 후 KDE 시스템 설정에서 수행합니다.

기존 `settings` bridge와 capability를 재사용합니다. 설치되지 않은 모듈은 숨기고 실행 직전에도 설치 정보를 확인합니다. 독립 Wayland 세션에서는 Plasma 설정을 노출하지 않습니다. 모듈 설치 여부는 장치의 물리적 연결이나 모든 옵션의 지원 여부를 보장하지 않습니다.

## 세션 작업의 지연 실행 방지

Plasma와 독립 셸의 공통 작업 전달 경로에서 잠금·로그아웃·다시 시작·종료·절전 요청은 장치 조작이나 같은 화면의 다른 작업이 끝날 때까지 대기열에 넣지 않습니다. 작업이 진행 중이면 기존 안내로 다시 시도하도록 알립니다. 다른 화면의 공유 장치 쓰기가 끝나더라도 이전 세션 요청은 실행되지 않습니다. 사용자가 다시 명시적으로 요청한 경우에만 시작합니다. 독립 셸에서 별도로 실행하는 전원/잠금 경로와 기존 확인 화면·권한 검사는 변경하지 않습니다.

회귀 검사는 공통 전달 함수와 큐 정책, 실제 Qt 대역의 두 화면·공유 장치 쓰기 경합을 대상으로 합니다. 실제 세션의 잠금/로그아웃은 자동 검사에서 실행하지 않습니다.

## 실제 세션에서 남은 확인

이번 환경에는 Quickshell·KWin·Plasma 세션이 없습니다. 아래 항목은 자동 검사의 대역을 실제 서비스로 바꾸어 확인해야 합니다.

- 두 출력에서 제어 센터를 열고 음량·밝기·무선 상태가 함께 갱신되는지, 조작 중 출력 제거 후 다른 화면의 조작이 이어지는지.
- 실제 KWin에서 두 창 배치 → 한 창 종료 → 남은 창 복원, 창의 복원 거부, 출력 방향·배율 변경.
- Plasma 알림 위젯 유무, 사용자 플러그인, 실제 D-Bus 서비스 인계와 단축키.
- 실제 배터리 탈착·완충·충전 제한과 기기별 CLI의 연결 실패·복구.

생산 QML의 화면 조작 검사는 `ScreenShell.qml`의 action 함수·블록·구독·소멸 부분을 구조적으로 추출한 최소 fixture를 사용합니다. 전체 Wayland 입력 영역이나 물리 태블릿의 입력을 시험했다는 의미는 아닙니다.

## API·규격 근거

- [Quickshell 0.3.2 Process](https://quickshell.org/docs/v0.3.2/types/Quickshell.Io/Process/)
- [Quickshell 0.3.2 StdioCollector](https://quickshell.org/docs/v0.3.2/types/Quickshell.Io/StdioCollector/)
- [Quickshell 0.3.2 UPowerDevice](https://quickshell.org/docs/v0.3.2/types/Quickshell.Services.UPower/UPowerDevice/)
- [Desktop Entry 값과 이스케이프](https://specifications.freedesktop.org/desktop-entry/latest/value-types.html)
- [Desktop Entry 지역별 키](https://specifications.freedesktop.org/desktop-entry/latest/localized-keys.html)
- [Icon Theme 명세](https://specifications.freedesktop.org/icon-theme/latest/)
