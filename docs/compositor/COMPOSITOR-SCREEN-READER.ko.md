# 화면 낭독기(Orca) 키보드 연동

마시멜로 컴포지터는 Wayland에서 Orca가 키 입력을 듣고 자기 단축키(Orca 키 + 다른 키)를 가져갈 수 있도록 `org.freedesktop.a11y.KeyboardMonitor` D-Bus 인터페이스를 제공합니다. 로드맵 AC-01(화면 읽기)과 [COMPOSITOR-DESKTOP-QUALITY.ko.md](../archive/COMPOSITOR-DESKTOP-QUALITY.ko.md) 완료 조건 6(보조 기술 연동)의 컴포지터 쪽 작업입니다.

## 왜 필요한가

X11에서는 화면 낭독기가 X 서버에서 키를 직접 가져갔습니다. Wayland에서는 컴포지터만 모든 키를 보므로 컴포지터가 낭독기에게 키를 넘겨줘야 합니다. Orca 49 이후와 AT-SPI의 `a11y-manager` 장치 백엔드는 이 일을 아래 인터페이스로 요청합니다. GNOME(Mutter 48+), KDE(KWin 6.4+), niri(25.08+)가 같은 인터페이스를 구현합니다.

| 항목 | 값 |
| --- | --- |
| 세션 버스 이름 | `org.freedesktop.a11y.Manager` |
| 객체 경로 | `/org/freedesktop/a11y/Manager` |
| 인터페이스 | `org.freedesktop.a11y.KeyboardMonitor` |
| 메서드 | `GrabKeyboard()`, `UngrabKeyboard()`, `WatchKeyboard()`, `UnwatchKeyboard()`, `SetKeyGrabs(au modifiers, a(uu) keystrokes)` |
| 신호 | `KeyEvent(b released, u state, u keysym, u unichar, q keycode)` |

## 동작

- **지켜보기(Watch):** 모든 키 누름·뗌을 낭독기에게 알립니다. 앱도 그대로 키를 받습니다(타이핑 에코용).
- **낭독기 수정 키(SetKeyGrabs의 modifiers):** 예를 들어 Insert나 Caps Lock. 처음 누르면 앱에 보내지 않고 낭독기만 받습니다. 누르고 있는 동안의 다른 키도 낭독기 차지입니다. 키 반복 지연(`[keyboard] repeat_delay`, 기본 200ms) 안에 두 번 누르면 두 번째는 앱에 갑니다(Caps Lock 두 번 눌러 대문자 잠금 전환).
- **낭독기 단축키(SetKeyGrabs의 keystrokes):** `(keysym, 수정 키 마스크)`가 정확히 맞는 키는 낭독기만 받습니다. 수정 키가 적용된 keysym과 Shift 없는 keysym 모두와 비교합니다.
- **전체 잡기(GrabKeyboard):** 모든 키를 낭독기만 받습니다(Orca의 학습 모드 등).
- 누른 키를 낭독기가 가져갔으면 그 키의 뗌도 앱에 가지 않습니다. 반대로 앱이 받은 누름의 뗌은 앱에 갑니다.
- 컴포지터 단축키에도 낭독기가 먼저 알림을 받습니다. 낭독기가 가져간 키는 컴포지터 단축키도 실행하지 않습니다(아래 예외 제외).

## 보안 모델

키 입력에는 비밀번호와 개인 대화가 들어 있습니다. 그래서 다음 규칙을 세웠습니다.

### 1. 누가 쓸 수 있나: `[accessibility] keyboard_monitor`

| 값 | 허용 대상 | 설명 |
| --- | --- | --- |
| `"launched"` (기본값) | 컴포지터가 직접 실행한 화면 낭독기 프로세스와 그 자식 | `toggle-screen-reader`(기본 Super+Alt+S)나 `screen_reader_autostart`로 실행한 프로세스 ID만 믿습니다. D-Bus 데몬이 커널(SO_PEERCRED)에서 얻은 호출자 PID를 `GetConnectionUnixProcessID`로 확인하고, 부모 프로세스를 최대 8단계까지 거슬러 올라가 실행한 PID인지 봅니다. 낭독기가 끝나거나 끄면 즉시 신뢰를 거둡니다. 다른 방법으로 실행한 Orca는 키를 받지 못합니다. |
| `"bus-name"` | `allowed_bus_names`(기본 `org.gnome.Orca.KeyboardMonitor`) 이름을 가진 연결 | GNOME·KDE와 같은 방식이라 Orca를 어떻게 실행하든 동작합니다. 하지만 세션 안의 어떤 프로그램이든 그 이름을 먼저 가져갈 수 있습니다(공개된 개념 증명 있음). 그 이름을 놓으면 등록이 바로 끝납니다. |
| `"off"` | 아무도 없음 | 모든 요청을 `AccessDenied`로 거절합니다. |

기본값을 `"launched"`로 둔 이유: 같은 사용자로 실행되는 아무 프로그램이 이름만 가져가서 키로거가 될 수 있는 `"bus-name"`보다 안전하고, 컴포지터가 낭독기를 직접 켜고 끄는 마시멜로 구조와 맞습니다. 설정을 다시 읽을 때 정책이 바뀌면 기존 등록은 모두 끝나며, 낭독기는 다시 요청해야 합니다.

`UngrabKeyboard`·`UnwatchKeyboard`와 빈 `SetKeyGrabs`는 자기 등록을 지우는 일이라 권한 없이 받습니다.

### 2. 신호는 등록한 연결에만

`KeyEvent`는 방송하지 않고 등록한 클라이언트의 고유 이름으로만 보냅니다. 다른 프로그램이 `KeyEvent` 일치 규칙을 걸어도 받지 못합니다(D-Bus 데몬이 대상이 정해진 신호를 다른 연결에 전달하지 않음). 연결이 끊기면 등록도 지웁니다.

### 3. 잠금 화면

세션이 잠기는 중이거나 잠긴 동안에는 어떤 키도 알리지 않고 가져가지도 않습니다. 잠금 화면 비밀번호는 낭독기를 포함해 어떤 모니터에도 가지 않습니다. 잠기기 전에 가져간 키의 뗌만 계속 막아, 앱이 짝 없는 뗌을 받지 않게 합니다.

### 4. 비상 키는 못 가져감

VT 전환(Ctrl+Alt+F1~F12), `quit`(기본 Super+Ctrl+Alt+Escape, 확인 없이 비상 종료), `release-pointer`, `toggle-screen-reader` 단축키는 전체 잡기 중에도 컴포지터가 처리합니다. 낭독기가 오작동해도 키보드를 잃지 않고, 낭독기를 끌 수 있습니다. 낭독기에게 알림은 갑니다.

### 5. 자원 한도

클라이언트 8개, 클라이언트당 수정 키 16개·단축키 4096개까지 받습니다. 넘으면 `LimitsExceeded`로 거절합니다.

### 6. 언제 켜지나

컴포지터가 키보드를 가진 **네이티브 세션**에서만 세션 버스에 이름을 올립니다. 중첩(winit)·headless 실행은 호스트 데스크톱의 서비스를 건드리지 않습니다. `MARSHMALLOW_A11Y_BUS=1`로 강제로 켜고 `=0`으로 끕니다. 세션 버스가 없거나 이름을 이미 다른 프로그램이 가졌으면 기록만 남기고 컴포지터는 그대로 동작합니다.

## 알려진 한계

- **앱 안 비밀번호 칸:** 허용된 낭독기는 앱의 비밀번호 칸에서 치는 키도 받습니다. GNOME·KDE도 같습니다. 컴포지터가 알 수 있는 칸 종류 정보(text-input의 content type)는 Smithay 0.7이 입력기에만 넘기고 보관하지 않아, 깔끔하게 걸러 낼 방법이 아직 없습니다. 그래서 신뢰 대상을 좁히는 쪽(기본 `"launched"`)으로 막았습니다.
- **Caps Lock을 Orca 키로 쓸 때:** 낭독기가 가져간 Caps Lock 누름도 xkb 상태에는 반영되므로, 다음에 앱에 가는 키와 함께 대문자 잠금 상태가 앱에 전달될 수 있습니다. 데스크톱 배치(Insert)를 권장합니다.
- **실제 Orca로는 아직 확인하지 않았습니다.** 판단 로직, 실제 키보드 경로, 별도 `dbus-daemon`을 띄운 D-Bus 왕복은 자동 시험으로 확인했지만, 네이티브 세션에서 Orca 49+를 실행해 음성까지 듣는 확인은 남아 있습니다.
- 화면 내용 읽기 자체(AT-SPI 접근성 트리)는 앱과 툴킷 몫입니다. 컴포지터는 키 연동만 합니다.

## 설정 예

```toml
[accessibility]
keyboard_monitor = "launched"   # "bus-name", "off"
screen_reader = ["orca"]
screen_reader_autostart = false
# allowed_bus_names = ["org.gnome.Orca.KeyboardMonitor"]  # bus-name일 때만

[[binding]]
keys = "Super+Alt+S"            # 기본값과 같음
action = "toggle-screen-reader"
```

## 코드 위치

| 파일 | 내용 |
| --- | --- |
| `compositor/src/a11y_keyboard.rs` | 어떤 키를 누구에게 알리고 앱에서 막을지 정하는 순수 로직, 신뢰 정책 |
| `compositor/src/a11y_dbus.rs` | zbus 4.4 서비스(전용 스레드의 tokio 런타임), 권한 확인, 유니캐스트 신호 |
| `compositor/src/screen_reader.rs` | 낭독기 실행·종료와 PID 추적 |
| `compositor/src/input.rs` | 키보드 필터에서 판단을 적용 |

## 시험

- `a11y_keyboard::tests`: 지켜보기·수정 키·단축키·두 번 누르기·잠금·비상 키·한도·정책 해석·PID 계보.
- `a11y_dbus::tests`: 별도 `dbus-daemon`에서 이름 없는 호출 거절, 신호가 다른 연결에 가지 않음, 이름을 놓으면 등록 해제, `"launched"`에서 이름만으로는 거절.
- `input::screen_reader_tests`: 실제 키보드 경로에서 가져간 키가 앱에 가지 않음, 잠금 중 무보고, 전체 잡기 중에도 종료 단축키 동작.
- `screen_reader::tests`, `config::tests`: 낭독기 실행·종료 시 신뢰 부여·회수, 설정 해석과 잘못된 값 거절.

`dbus-daemon`이 없는 개발 환경에서는 D-Bus 시험이 이유를 출력하고 건너뜁니다. CI(`CI` 환경 변수가 있는 곳)에서는 건너뛰지 않고 실패합니다.
