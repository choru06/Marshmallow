# Plasma 알림 센터

태블릿 셸의 **빠른 설정 → 알림 센터**를 누르면 KDE Plasma 시스템 트레이의 알림 보관함이 열립니다. 앱이 남긴 알림과 앱별 그룹, 읽지 않은 상태, 방해 금지 스위치는 Plasma가 관리합니다. 보관함을 닫을 때 Plasma가 읽은 시각을 갱신합니다. 앱마다 기록을 남길지와 알림 배지를 표시할지는 KDE 시스템 설정의 알림 항목에서 조정할 수 있습니다. [KDE 알림 설정](https://docs.kde.org/stable_kf6/en/plasma-workspace/kcontrol/notifications/index.html)

## 사용 환경

Plasma 패널에 알림 위젯이 있어야 합니다. 기본 시스템 트레이 안에 있거나 패널에 따로 추가한 위젯을 사용할 수 있습니다. 기존 알림 서비스가 Plasma 소유인지 확인한 뒤, 등록된 알림 기록 단축키 또는 해당 위젯의 활성화 동작을 호출합니다. 단축키의 키 조합은 사용자가 정한 상태로 유지됩니다. [Plasma 위젯 활성화 구현](https://github.com/KDE/libplasma/blob/v6.8.3/src/plasma/applet.cpp)

등록된 단축키가 없는 기본 패널에서는 Linux 접근성 인터페이스인 AT-SPI를 통해 시스템 트레이의 알림 버튼을 누릅니다. 트레이에서 벨이 평소에 숨겨져 있어도 숨긴 아이콘 목록의 같은 버튼을 사용할 수 있습니다. Plasma가 노출한 트레이 버튼을 대상으로 하므로 화면 위치와 해상도에 의존하지 않습니다. Plasma 버전이나 사용자 지정 트레이가 다른 접근성 구조를 제공하면 셸이 안내 문구를 표시합니다. [트레이의 접근성 동작](https://github.com/KDE/plasma-workspace/blob/v6.8.3/applets/systemtray/qml/AbstractItem.qml) · [위젯 활성화 연결](https://github.com/KDE/plasma-workspace/blob/v6.8.3/applets/systemtray/qml/PlasmoidItem.qml)

실행 환경에는 Python 3와 `dbus-python`이 필요합니다. 트레이 버튼 방식은 PyGObject, AT-SPI 2 및 해당 세션의 접근성 버스를 사용합니다. 최신 Plasma에서 각 언어의 알림 버튼 이름은 설치된 Qt 도구 `qtplugininfo`로 시스템 플러그인의 메타데이터에서 읽습니다. 셸 모듈은 사용자가 버튼을 누를 때만 연결하고 알림 본문이나 기록을 저장하지 않습니다.

## 셸 연결

`import "notification-center" as NativeNotifications`와 `NativeNotifications.NotificationCenter { id: center }`를 선언하고 버튼에서 `center.open()`을 호출합니다. 전체 화면 레이어가 닫힌 뒤 호출하면 Plasma 팝업을 바로 조작할 수 있습니다. `busy`는 요청 진행 여부, `opened()`는 시스템이 동작을 수락했음을 나타냅니다. `failed(string reason)`은 표시할 한국어 안내를 전달합니다.

## 확인한 동작

테스트용 KWin과 Plasma 6.8.3의 기본 트레이에서 알림이 없는 경우와 별도 앱에서 검증 알림을 보낸 경우를 각각 실행했습니다. 두 경우 모두 보관함이 열렸고, 빈 목록 안내 또는 검증 알림의 제목과 본문, 방해 금지 스위치가 실제 화면에 표시됐습니다. 세 번째 세션에서는 단축키가 등록된 패널의 알림 위젯을 열었습니다. 세 경우 모두 실행 전후 알림 서비스 소유자는 같은 Plasma 프로세스였습니다.
