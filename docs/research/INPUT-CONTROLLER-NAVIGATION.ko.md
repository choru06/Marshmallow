# 입력 경험 통합 IV — 물리 게임패드 탐색과 의미 키의 단일 실행

2026-12-09 · Wave 5B 통합 main 16a4d8c5에서 시작. #1458은 해당 통합 커밋에 반영되어 종료되었고, #1512/#1533은 별도 검토 중이므로 중복 구현하지 않는다.

## 네이티브 게임패드 (옵트인)

기존 독립 세션 실행 인자에 다음을 추가한다. /dev/input/eventN은 재사용될 수 있으므로 안정적인 udev by-id 또는 by-path의 *-event-joystick symlink만 허용한다.

```sh
# 기존 --native-output/--headless-gles 등 네이티브 실행 옵션 뒤에 추가
--controller-device /dev/input/by-id/usb-EXAMPLE-event-joystick
# 선택: 실제 장치의 ABS_X/ABS_Y 값 범위를 확인한 경우에만 추가
--controller-stick-range -32768:32767
```

기본값은 비활성화. 지정 장치가 joystick으로 분류되며 현재 seat에 속하는지 검사하고 libseat를 통해 읽기 전용 broker fd를 얻는다. 키보드로 분류된 장치는 거부한다. raw eventN, 일반 파일, 다른 seat, 변경된 open identity는 거부한다. EVIOCGRAB/uinput을 사용하지 않으며 임의 키 입력을 생성하지 않는다. 게임과 일반 앱의 evdev 이벤트는 그대로 전달된다. VT pause에서 controller source를 제거하고 opt-in resume에서 장치를 재검증한다. 분리/동기화 오류 발생 시 해당 adapter만 비활성화하고 compositor는 계속 동작한다. 안정적인 symlink로 다시 실행하거나 VT resume에서 재연결할 수 있다.

| 입력 | Overview 동작 |
| --- | --- |
| Guide (BTN_MODE) | 열기/이미 열린 Overview 소유권 얻기/취소 |
| D-pad (버튼 또는 HAT0) | 물리 방향 이동 |
| 왼쪽 stick (옵션 범위 지정 시) | 물리 방향 이동 |
| South (A 또는 Cross 위치) | 선택 확정 |
| East (B 또는 Circle 위치) | 취소 |
| L1/R1 | 이전/다음 페이지 |

Guide를 보내지 않는 장치는 이번 adapter에서 열 수 없다. 이는 게임에서 Start/A/D-pad를 사용할 때 시스템이 임의로 개입하지 않도록 명시적 입구를 택한 것이다. 마우스/키보드/터치의 의도적 입력, 창 목록 변경, Overview 닫기/재열기에서 소유권 generation을 폐기한다. 기존 lock/grab/shortcut inhibitor/레이어 포커스/터치/viewport swipe 경계를 통과하지 않는다. 일반 앱에서 D-pad/A/B를 키보드로 변환하지 않는다.

SYN_REPORT마다 단 하나의 의미 명령. HAT와 BTN_DPAD 신호는 OR, 반대 방향은 상쇄, 대각선은 기존 방향 유지. 보정된 stick은 0.60 진입 / 0.35 이탈 / 0.15 대각선 전환 차이로 떨림을 억제. 범위는 사용자가 확인한 두 축의 공통 최솟값/최댓값만 허용한다. 압력이나 장치별 자동 calibration을 추정하지 않는다. 첫 방향 반복 350ms, 다음 100ms; 지연 시 catch-up 없음. 불완전 frame은 반복을 일시 중지한다. 한 poll에서 하나의 action만 실행하고 250ms 이상의 poll 지연은 소유권과 대기 입력을 폐기한다. SYN_DROPPED를 포함한 배치는 전체를 거부하고 resync ioctl 없이 재개하지 않는다. 입력 읽기는 opt-in 시 16ms timer, 256개 record 제한으로 차단한다. 이는 물리 측정 지연 수치가 아니다.

## 셸 키보드/의미 키

공통 SemanticKeys.js에서 Return, keypad Enter, Select의 일반 modifier/활성화/auto-repeat/release 계약을 정의한다. 기존 TouchButton 정책을 그대로 추출하며 launcher 결과 행, 계산 결과, 최근 앱, app tile까지 동일한 계약을 적용한다. Search TextInput의 첫 Enter와 IME composition은 native Qt에 맡기고 반복 Enter는 소비한다. Select는 조합 중이 아닐 때만 실행한다. 검색 범위 popup은 같은 키의 fresh press/release가 모두 있을 때만 열며 포커스/활성/표시 상태가 바뀌면 arm을 폐기한다. NativeSwitcher의 Select를 추가하고 반복 confirm/cancel을 금지한다. 방향 repeat와 Space 기본 동작은 유지한다.

## 근거 및 검증

- [Linux Gamepad Specification](https://kernel.org/doc/html/latest/input/gamepad.html), [Linux input event codes](https://docs.kernel.org/input/event-codes.html), [libinput udev seat classification](https://wayland.freedesktop.org/libinput/doc/1.29.0/device-configuration-via-udev.html), [Qt Keys](https://doc.qt.io/qt-6/qml-qtquick-keys.html).
- 실제 Node v22.16.0에서 신규 test_semantic_keys.js 3개 통과. source/test 파일을 Git blob SHA와 대조해 동일한 바이트임을 확인. 144 activation 조합, 80 search/IME 조합, 100 held repeats 포함.
- Rust: native-endian input record decoder, explicit Guide, digital dedup, repeat, neutral/ownership, SYN_DROPPED, signed/unsigned calibration/hysteresis, partial frame, mixed frame, seat classification, headless 실제 compositor session/lock/no-injection, CLI tests 추가. Cargo/rustc가 없어 실행하지 못했다.
- Qt: launcher Select 및 orphan release, NativeSwitcher Select 회귀 추가. Qt 런타임 미설치로 미실행.
- 로컬 git clone DNS 제한. GitHub API에서 고정 commit을 기준으로 변경. 전체 CI 및 물리 컨트롤러 검증 전 draft를 유지한다.
- D-pad+analog 혼합, USB/BT unplug/VT pause/resume, Guide 미지원 모델, calibration, actual input-to-photon, Qt IME, 접근성 및 앱 상호운용을 실기기에서 확인할 것. 자동 hotplug/discovery, SDL mapping DB, 사용자 버튼 remapping, controller-driven 일반 앱/셸 전체 포커스, rumble은 범위 밖이다. 이 PR은 물리 게임패드 입력 기반을 제공하지만 전체 제품의 게임패드 지원을 완성했다고 주장하지 않는다.
