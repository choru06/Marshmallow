# 앱 실험실 코드 리뷰와 안정성 보강 (2026-12-02 기록)

> **역사적 기록 안내**: 2026-12-02 통합 시점의 리뷰·검증 기록입니다(현재 `main` `df8ca143`에는 이후 개선 및 79개 QML 스위트가 반영되어 있습니다; [VERIFICATION.md](../../VERIFICATION.md)).

2026-12-02. [PR #2](https://github.com/choru06/Marshmallow/pull/2)의 `9ddf5fb`에는 로컬 아이콘 생성과 앱별 Qt Widgets·GTK 3 외형 프로필이 이미 구현되어 있습니다. 해당 구현을 테마 공방 브랜치에 통합한 뒤, 실제로 재현한 오류를 수정하고 회귀 검사를 추가했습니다. 사용 방법과 지원 범위는 [앱 실험실 안내](../APP-LAB.ko.md)를 참고하세요.

## 발견한 문제와 수정

| 경로 | 재현한 문제 | 수정과 확인 |
| --- | --- | --- |
| SVG 배지 합성 | 원본 `viewBox` 밖의 도형이 배지와 투명 모서리를 덮었습니다. | 원본 비율의 뷰포트 마스크와 각인 필터 영역을 고정했습니다. QtSvg 실제 픽셀로 모서리·여백과 세 스타일을 확인했습니다. |
| SVG 수치 처리 | 직접 속성에서는 막힌 `1e999` 같은 수치가 CSS 선언에서는 통과했고, 극히 작은 `viewBox`는 무한대 변환을 만들었습니다. | 속성과 CSS에 같은 유한값·크기 제한을 적용하고 배치 변환도 검사합니다. 원본 ID와 생성 ID의 분리도 유지합니다. |
| 미리보기·적용 아이콘 캐시 | 캐시 내용과 자체 계산 해시를 함께 바꾸면 스크립트나 외부 참조를 포함한 SVG를 적용할 수 있었습니다. | 적용 직전과 저장된 아이콘 조회 시 정적 SVG 계약을 다시 검증합니다. 메타데이터 아래 숨은 요소, 외부 참조, 실행 요소와 잘못된 생성 크기도 거부하며 기존 정상 설정은 보존합니다. |
| 파일·JSON 입력 | `.desktop`, 상태·잠금·캐시 경로의 FIFO가 요청을 멈췄습니다. 깊게 중첩된 JSON은 정상 오류 응답 대신 예외를 냈습니다. | 파일을 비차단으로 연 뒤 열린 파일의 종류·크기를 확인하고 읽기 길이도 제한합니다. 깊은 JSON은 구조화한 오류로 반환합니다. 격리한 HOME/XDG의 아이콘 경로도 일관되게 읽습니다. |
| 오래된 미리보기 | 미리보기 생성 후 색·밝기·반경을 바꾸어도 이전 아이콘을 적용할 수 있었습니다. | 생성 요청의 실제 색·밝기·반경을 기록해 현재 편집값과 비교합니다. 조합이 다르면 다시 생성할 때까지 적용을 막습니다. 같은 HEX의 표기 변경이나 실행 엔진 변경은 재생성을 요구하지 않습니다. |
| 프로세스·응답 처리 | 종료 요청을 무시하는 작업은 시간 초과 뒤에도 끝나지 않을 수 있었고, 비정상 종료와 정상 JSON이 섞이면 성공으로 보일 수 있었습니다. | 30초 제한 후 종료를 요청하고 3초 뒤에도 살아 있으면 종료 신호를 보냅니다. 비정상 종료는 성공으로 처리하지 않습니다. stdout·종료 신호를 모두 정리한 뒤 다음 요청을 시작합니다. |
| 응답·선택 상태 | 불완전한 성공 응답이 화면 상태를 덮거나 이전 요청의 목록 갱신이 새 앱 선택을 되돌릴 수 있었습니다. | 앱 식별자·프로필·엔진·미리보기 항목과 로컬 URL을 검증한 뒤 상태를 반영합니다. 결과 확인 실패 시 이미 실행된 작업의 상태를 새로 고치도록 안내합니다. 갱신은 현재 선택이 그대로일 때만 반영합니다. |
| 저장 전 실행 준비 | 앱 실행 이후 상세 정보 읽기가 실패하면 앱이 시작되었는데도 실패로 응답했습니다. | 실패할 수 있는 상세 조회를 먼저 완료합니다. 그 조회가 실패하면 앱 프로세스를 시작하지 않는지 검사합니다. |
| Qt 표준 컨트롤 | 큰 반경에서 작은 버튼이 각져 보이고, 숫자 입력기의 화살표가 사라지며, 극단적으로 밝거나 어두운 강조색에서 키보드 초점이 보이지 않았습니다. | 작은 컨트롤·툴팁의 반경을 제한하고 숫자 입력기의 기본 프레임과 화살표를 유지합니다. 초점 대비가 부족하면 전경색을 사용합니다. 실제 위젯의 픽셀과 위·아래 화살표 클릭을 검사합니다. |
| 셸과의 설정·키보드 연결 | 셸의 8–40px 반경 중 일부를 앱 프로필이 거부하고, 두 사용자 색을 쓰는 모드의 강조색이 기본 프로필에 이어지지 않았습니다. 목록에서 Enter로 선택하는 흐름도 보완이 필요했습니다. | 프로필 반경을 8–40px로 맞추고 활성 사용자 강조색을 이어받습니다. 300×240 화면에서 목록 이동·자동 스크롤·Enter 선택을 검사합니다. 선택만으로 앱을 실행하지 않습니다. |

캐시의 체크섬·앱별 토큰 검사는 계속 사용하며 SVG 내용 검증을 추가했습니다. 생성 결과는 32–512px 정사각형과 `0 0 64 64` viewBox를 유지합니다. 생성기가 추가하는 래퍼에만 깊이·노드 수 여유를 주며, 입력 원본의 제한은 늘리지 않았습니다.

## 검증 결과

Linux, Python, Qt/PySide6 **6.12.1**, offscreen/software 환경에서 확인했습니다.

| 검사 | 결과와 범위 |
| --- | --- |
| 전체 Qt Quick | **20 suites / 279 passed / 0 failed / 0 skipped**, QML 경고 0. 초기화·정리 항목 포함 |
| 위 Qt 집계 중 앱 실험실 | 화면·상태 22, 전송 11, 셸 연동 8, 합계 **41 passed** |
| 아이콘 생성 | `test_lab_icons.py` **26개 통과**. 실제 QtSvg 렌더 포함 |
| 앱 프로필·테마 | `test_lab_themes.py` **14개 통과**. 실제 Qt Widgets 입력·픽셀 검사 포함 |
| 저장·CLI·실행 요청 | `test_app_lab.py` **27개 통과** |
| 설치된 실행 경로 | `test_lab_install.py` **1개 통과**. 설치 복사본의 CLI, 실행 인수·환경·작업 폴더·QSS, 제거 후 개인 데이터 보존 |
| 설정 스키마 | **287 assertions 통과** |
| 테마·조합·왕복·색 대비 | **20,221 assertions 통과** |
| 기존 패키지·시스템 표면·배경 패키지 | 각각 **15개·2개·3개 통과** |
| 디자인 생성물 | `source/build_design.py --check` 통과 |

GTK **3.24.49**에서는 생성 CSS 8가지 조합의 구문과 파싱 경고 0을 확인했습니다. GTK 네이티브 화면의 외형을 검증한 결과는 아닙니다. Qt 검사는 표준 위젯으로 만든 별도 시험 창을 사용하며, 임의의 설치 앱을 실행하지 않습니다. 실행·저장 실패와 프로세스 신호 경계에는 격리한 사용자 데이터, 테스트 실행파일과 서비스 대역을 사용합니다.

현재 환경에는 Quickshell·KWin이 없습니다. 실제 Wayland 배치·흐림·하드웨어 렌더러·물리 터치와 앱마다 다른 자체 UI는 이 결과의 범위 밖입니다. 푸딩·젤리 재질과 토핑·두 겹 효과는 셸 표면의 기능이며, 앱 내부 프로필은 지원하는 표준 컨트롤의 색·밝기·반경을 다룹니다.

## 재현 명령

저장소 루트에서 실행합니다. Qt 검사는 PySide6.QtQuickTest 또는 호환 Qt 테스트 실행기가 필요합니다.

```sh
python3 -B tests/test_lab_icons.py
python3 -B tests/test_lab_themes.py
python3 -B tests/test_app_lab.py
python3 -B tests/test_lab_install.py
python3 -B tests/shell_components.py --require-runtime
node tests/test_settings_schema.js
node tests/test_theme_catalog.js
python3 -B tests/verify.py
python3 -B tests/test_system_surfaces.py
python3 -B tests/test_wallpaper_manifest.py
python3 -B source/build_design.py --check
```

## 주요 변경 파일

- [SVG 생성·검증](../../apps/lab/icon_renderer.py), [파일 읽기](../../apps/lab/file_io.py), [상태 저장](../../apps/lab/storage.py), [요청 처리](../../apps/lab/manager.py)
- [앱 목록](../../apps/lab/catalog.py), [원본 아이콘 검색](../../companion-shell/app-icons/originals.py), [CLI](../../apps/lab/cli.py)
- [Qt·GTK 테마 어댑터](../../apps/lab/theme_adapter.py)
- [실험실 화면](../../companion-shell/AppLab.qml), [상태](../../companion-shell/AppLabState.qml), [프로세스 전송](../../companion-shell/AppLabTransport.qml)

### 공식 참고 자료

- [Qt Widgets 스타일시트 속성과 컨트롤](https://doc.qt.io/qt-6/stylesheet-reference.html)
- [Qt SVG 확장 지원](https://doc.qt.io/qt-6/svgextensions.html)
- [GTK 3 CSS 속성](https://docs.gtk.org/gtk3/css-properties.html)
- [freedesktop.org Exec 필드 규칙](https://specifications.freedesktop.org/desktop-entry/latest/exec-variables.html)
