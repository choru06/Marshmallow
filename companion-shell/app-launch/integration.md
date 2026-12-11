# 앱 보관함에서 Marshmallow 테마 쓰기

**빠른 설정 → 모양과 움직임 → 지원 앱에도 테마 사용**을 켜고 앱 보관함에서 Dolphin을 여세요. 새로 시작한 앱의 버튼, 입력란, 탭, 선택 항목에 셸에서 고른 색과 둥근 모서리가 적용됩니다. 기본 색은 딸기우유입니다. 이미 열려 있는 앱이 새 창을 대신 열면 기존 스타일을 이어받습니다.

| 앱 | 앱 보관함에서 테마를 적용하는 범위 |
| --- | --- |
| Dolphin, Gwenview, Okular, Konsole | 시스템 패키지의 기본 실행 항목. Konsole은 툴바 등 Qt 위젯에 적용되며 터미널 글자색은 프로필이 정합니다. |
| 사용자 지정 실행 항목, Flatpak, Snap, D-Bus 활성화 항목, 앱의 하위 동작 | Quickshell의 원래 실행 경로를 사용합니다. |

스위치의 기본값은 꺼짐입니다. 앱을 다시 열 때 새 설정을 사용합니다. 개별 앱을 직접 실행할 때 쓸 수 있는 옵션은 [Qt 앱 스타일 안내](../../apps/README.ko.md)에 있습니다.

## 셸 연결

앱 실험실에서 저장한 개별 프로필이 있으면 그 프로필을 먼저 사용합니다. desktop ID의 대소문자를 보존해 다른 앱으로 잘못 연결되지 않게 하며, 여러 실행 요청은 순서대로 처리합니다. 실행 오류는 실패한 앱 이름과 함께 셸에 표시합니다. 이전 앱의 실행이 늦게 실패해도 다른 앱의 실행 확인과 다시 시도 경로를 중단하지 않습니다. 같은 앱의 실행 준비가 끝나기 전에는 모든 화면에 걸쳐 중복 요청하지 않으며, 전달하지 못한 대기 요청은 8초 뒤 만료합니다. 셸 루트의 실행 대기열은 화면이 제거되어도 유지되고, 완료·오류 안내는 처음 요청한 화면에만 전달됩니다. 다른 화면에서 같은 앱을 누르면 이미 실행 준비 중임을 알리고 새 요청을 만들지 않습니다. 도구가 성공을 반환해도 첫 창이 확인되거나 10초가 지나기 전까지 해당 앱의 중복 실행을 막습니다. 이미 열린 창이 있는 앱의 명시적인 새 창 요청은 기존 실행이 끝나면 다시 허용합니다. 창 관찰 시간이 지나면 실행 실패로 단정하지 않고 열린 창 확인과 수동 재시도를 안내합니다. 실행 도구가 응답하지 않거나 응답을 확인할 수 없으면 실패로 단정하지 않고 열린 창을 확인하도록 안내합니다. 도구 종료가 확인됐는데도 출력 종료 신호가 오지 않으면 3초 동안 응답을 기다린 뒤 종료된 전송 객체만 교체합니다. 이전 실행 요청을 자동으로 재실행하지 않으며 셸을 다시 시작하지 않고 다음 요청을 받을 수 있습니다. 이 경로는 새로 읽은 desktop 항목을 검증하고, 지원되는 Qt Widgets·GTK 3 프로그램만 생성한 스타일과 자식 프로세스 환경으로 실행합니다. 개별 프로필을 원복하면 위의 전체 Qt 앱 옵션과 기본 실행 경로로 돌아갑니다. [실험실](../../docs/APP-LAB.ko.md)

앱 보관함은 파일 상단에서 `import "app-launch" as AppLaunch`를 선언하고, 보관함 컴포넌트 안에 `AppLaunch.AppLauncher { id: appLauncher }`를 둡니다. 앱 타일과 검색 결과가 공유하는 실행 함수에서 다음 메서드를 호출합니다.

```qml
appLauncher.launch(entry, theme.styleApps, theme.flavour)
```

`entry`는 Quickshell의 `DesktopEntry`, `styleApps`는 불리언입니다. `flavour`에 쓸 수 있는 값은 `Strawberry`, `Cream`, `Lavender`, `Mint`입니다. Quickshell 0.3.2에서 Dolphin의 ID는 `org.kde.dolphin`이고 대응하는 파일명은 `org.kde.dolphin.desktop`입니다. [Quickshell DesktopEntry](https://quickshell.org/docs/v0.3.2/types/Quickshell/DesktopEntry/)

테마 실행 경로는 우선순위가 가장 높은 항목이 `/usr/share/applications`의 원본이고 프로그램이 `/usr/bin`의 해당 실행 파일일 때 사용합니다. 보관함에서 파일 없이 여는 동작이어서 기본 명령 뒤의 `%f`, `%F`, `%u`, `%U`는 빈 파일 목록에 해당합니다. 원래 명령에 다른 인수나 필드 코드가 있거나 스타일 파일이 빠진 경우에는 `entry.execute()`를 호출합니다. 테마 경로는 인수 배열로 전달하며 원래 작업 폴더를 보존합니다. [Desktop Entry 실행 규격](https://specifications.freedesktop.org/desktop-entry/latest/exec-variables.html)

## 확인한 동작

별도 KWin Wayland 및 D-Bus 세션에서 보관함 검색으로 두 앱을 열었습니다. 스위치를 켠 Dolphin 프로세스는 `Strawberry.qss`를 읽도록 실행됐고 KWin에 창이 나타났습니다. 스위치를 끈 Konsole은 원래 명령으로 열렸습니다. 별도의 데스크톱 항목과 하위 동작에서도 작업 폴더와 공백·달러 기호·세미콜론이 든 인수가 그대로 전달됐습니다. Gwenview와 Okular는 이 검증 환경에 설치되지 않았습니다.
