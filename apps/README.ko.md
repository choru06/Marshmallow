# Qt 앱에서 쓰기

딸기우유는 옅은 우윳빛 표면에 코코아색 글자를 씁니다. 아래 명령을 배포본의 최상위 폴더에서 실행하면 한 번 연 Qt Widgets 앱에 스타일을 적용합니다. 크림·라벤더·민트도 같은 모양을 공유합니다.

```sh
python3 apps/run_app.py -- dolphin
python3 apps/run_app.py --run -- dolphin --new-window
python3 apps/run_app.py --flavour Lavender --run -- dolphin --new-window
python3 apps/run_app.py --flavour Strawberry --dark --run -- dolphin --new-window
```

첫 줄은 실행할 명령을 보여 줍니다. Dolphin이 이미 실행 중일 때는 새 창을 기존 프로세스에서 열 수 있습니다. 다른 창을 먼저 닫고 실행하면 새 프로세스에서 스타일을 읽습니다.

## 모양과 움직임

- 일반 버튼과 검색 입력은 최소 48 논리 px를 확보합니다. 둥근 표면의 기준 반경은 16px입니다. 밝은 표면 아래에 코코아색 그림자를 주고, 버튼을 누르면 표면이 2px 내려가면서 그림자가 짧아집니다. 포커스에는 진한 강조색을 표시합니다.
- 버튼, 입력, 탭, 그룹의 그림자는 Qt의 9분할 이미지로 그립니다. 네 색상은 같은 팔레트와 기하 설정에서 생성되며, `styles` 폴더에는 QSS와 필요한 그림이 함께 들어 있습니다. [Qt 스타일시트의 border-image](https://doc.qt.io/qt-6/stylesheet-reference.html#border-image)
- 타사 앱에서는 기본·누름 상태가 즉시 전환됩니다. 갤러리의 저장·취소 버튼은 실제 Qt 애니메이션으로 90ms 동안 눌리고 280ms 동안 복귀합니다. 복귀 곡선은 OutBack이며 오버슈트 계수는 0.65입니다. 갤러리는 Qt 6.12의 시스템 움직임 줄이기 설정과 `--reduced-motion` 옵션을 지원합니다.
- 갤러리는 동봉된 SUIT Variable을 프로세스 안에서 불러옵니다. 글꼴 파일을 읽지 못하면 Qt의 시스템 글꼴을 사용합니다. 다른 앱의 글꼴, 문서의 서식, 아이콘 전용 글꼴은 앱 설정을 따릅니다.
- 표준 버튼·탭·입력과 Dolphin의 자체 파일 타일은 그리기 방식이 다릅니다. 파일 타일의 크기·포커스와 기존 앱의 목록 행 간격은 해당 앱이 정합니다. Qt Quick, GTK, 웹 콘텐츠의 화면은 각 도구에 맞춘 스타일이 필요합니다. [Qt 위젯 스타일시트](https://doc.qt.io/qt-6/stylesheet-syntax.html)

## 확인한 화면

| 화면 | 확인 결과 |
| --- | --- |
| [Qt 갤러리](../art/App-Styles.png) | Qt Widgets 6.12.1에서 네 색상 모두 버튼·입력·목록 행이 48px였습니다. 선택 행은 y=144–191, 다음 행은 y=192–239였습니다. 다음 행의 첫 픽셀과 중앙이 일반 행의 바탕색과 같았습니다. 네 색상에서 누름·오버슈트·정지를 확인했고, 움직임 줄이기 모드도 통과했습니다. |
| [Dolphin](../art/Dolphin.png) | Dolphin 26.08.3에 딸기우유 QSS를 적용했습니다. 실제 창의 도구 단추·위치 목록과 Aurorae 창 장식을 캡처했습니다. |
| [바탕 화면](../art/Workspace.png) | 별도 Wayland·D-Bus 세션과 임시 사용자 폴더에서 Dolphin과 Plasma를 1440×960으로 띄웠습니다. 캡처에는 연습용 서가, 떠 있는 창·독, 상태 패널, 배경 그림이 보입니다. |

갤러리를 조작하거나 검증용 PNG를 저장하려면 Qt 6 Widgets 개발 패키지와 C++ 컴파일러가 필요합니다. 편집한 예제 메모는 실행 중에 보관됩니다.

```sh
g++ -fPIC apps/preview.cpp -o /tmp/marshmallow-app-preview $(pkg-config --cflags --libs Qt6Widgets)
/tmp/marshmallow-app-preview -stylesheet apps/styles/Strawberry.qss --interactive
QT_QPA_PLATFORM=offscreen /tmp/marshmallow-app-preview -stylesheet apps/styles/Strawberry.qss --output /tmp/marshmallow-gallery.png
```

원본을 고친 뒤에는 `python3 apps/build_styles.py`로 네 가지 색상의 밝은·어두운 QSS와 그림자를 생성합니다. [밤 모드와 대비 측정값](../docs/legacy-plasma/DARK.ko.md) · [앱 전용 글꼴 등록](https://doc.qt.io/qt-6/qfontdatabase.html#addApplicationFont) · [Qt의 스타일시트 실행 옵션](https://doc.qt.io/qt-6/qapplication.html#styleSheet-prop)
