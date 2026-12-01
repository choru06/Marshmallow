# Firefox와 Chromium의 마시멜로 색상

데스크톱 브라우저의 탭과 도구 모음에 기본 **딸기우유**를 입힙니다. `Cream`은 크림, `Lavender`는 라벤더, `Mint`는 민트입니다. 각 색상 폴더에는 `manifest.json` 한 파일만 있습니다. 선언한 권한, 호스트 접근, 자바스크립트, 콘텐츠 삽입은 모두 0개입니다.

밝은 테마와 밤 테마를 함께 제공합니다. 딸기우유 밤은 `StrawberryDark`입니다. 각 브라우저에서 색상당 두 모드, 총 8개의 테마를 고를 수 있습니다. 아래 첫 명령은 배포한 manifest 16개를 대조하고 둘째 명령은 원본에서 다시 생성합니다. [밝은 팔레트](../../source/palettes.json) · [밤 팔레트](../../source/dark-palettes.json) · [생성기](build.py)

```sh
python3 apps/browser/build.py --check
python3 apps/browser/build.py
```

## Firefox에서 딸기우유 시험하기

별도 테스트 계정 또는 가상 데스크톱의 터미널에서 실행하세요. 평소 사용하는 프로필과 분리된 빈 프로필이 열립니다.

```sh
ff_trial=$(mktemp -d)
firefox --no-remote --profile "$ff_trial" 'about:debugging#/runtime/this-firefox'
```

1. **이 Firefox → 임시 부가 기능 로드**를 누르고 `apps/browser/firefox/Strawberry/manifest.json` **파일**을 고르세요. 다른 색은 같은 위치에서 색상 폴더만 바꿉니다.
2. 탭, 주소창, 브라우저 메뉴, 기본 새 탭의 색을 확인하세요.
3. 같은 개발 화면의 테마 카드에서 **제거**를 누르거나 테스트 브라우저를 완전히 종료하면 임시 로드가 해제됩니다. 테스트가 끝난 뒤 `ff_trial`로 만든 폴더도 지울 수 있습니다. [Mozilla의 임시 로드 안내](https://extensionworkshop.com/documentation/develop/temporary-installation-in-firefox/)

## Chromium에서 딸기우유 시험하기

로그인하지 않은 별도 테스트 프로필을 사용합니다. Chromium이 선택한 테마 폴더에 `Cached Theme.pak`을 만들 수 있어 시험용 복사본을 준비합니다.

```sh
cr_trial=$(mktemp -d)
cp -R apps/browser/chromium/Strawberry "$cr_trial/theme"
printf '%s\n' "$cr_trial/theme"
chromium --user-data-dir="$cr_trial/profile" --no-first-run --disable-sync 'chrome://extensions'
```

1. **개발자 모드 → 압축해제된 확장 프로그램 로드**를 누르고 `printf`가 표시한 **폴더**를 고르세요. 그 안에 `manifest.json`이 있습니다. 다른 색은 `cp` 명령의 `Strawberry`를 바꿔 새 시험 폴더에서 시작하세요.
2. 새 탭을 열어 창틀, 도구 모음, 주소창과 기본 새 탭의 배경을 확인하세요. 브라우저가 대비를 위해 지정색을 조정할 수 있습니다.
3. 브라우저를 닫아도 테마는 해당 시험 프로필에 남습니다. `chrome://settings/appearance`에서 **기본 테마 사용**을 누르세요. 빌드에 따라 **기본값으로 재설정**이라고 표시됩니다. 원래 리눅스 테마로 돌아가려면 **QT 사용** 또는 **GTK 사용**을 고르고, 다른 사용자 테마를 썼다면 해당 테마를 다시 선택하세요. 테스트를 마치고 브라우저를 완전히 종료한 뒤 `cr_trial`로 만든 폴더를 지워도 됩니다. [Chromium의 압축 해제 테마 시험](https://chromium.googlesource.com/chromium/src/+/refs/heads/main/chrome/browser/themes/theme_service_unittest.cc) · [Chrome의 기본 테마 복원](https://support.google.com/chrome_webstore/answer/148695)

## 적용 범위와 실동작

| 앱·화면 | 테마가 정하는 항목 | 확인한 범위 |
| --- | --- | --- |
| 데스크톱 Firefox | Manifest V2의 탭·도구 모음·주소창·메뉴·사이드바·기본 새 탭 색. 주소창 포커스와 선택 글자, 버튼 호버·누름 배경색을 구분 | Firefox 161.0에서 네 색을 각각 가로 1000×700·세로 680×1000으로 임시 로드·제거(총 8회). 선택 탭·주소창·도구 모음·새 탭 배경색, 실제로 연 메뉴의 색, 기본 테마 복귀 확인 |
| 데스크톱 Chromium | Manifest V3의 RGB 색 배열로 창틀·탭·도구 모음·주소창·북마크·기본 새 탭 지정. 브라우저가 버튼의 호버·누름·포커스 상태를 그림 | CachyOS Chromium과 Chrome for Testing 158.0.8127.88에서 네 색을 로드하고 해제. 두 빌드 모두 창 캡처의 탭 프레임·도구 모음·새 탭 배경이 팔레트 RGB와 일치. 배포판 Chromium의 민트는 KDE 폴더 선택기로도 직접 로드하고 설정에서 해제 |
| 웹페이지·웹앱·자체 새 탭 확장 | 사이트나 해당 확장의 CSS와 환경설정이 글꼴·여백·그림자·배경을 결정 | Firefox에서 로컬 한글 HTML의 본문 배경·글자색, Chromium에서 테스트 HTML의 `#264249` 배경 픽셀이 네 색 전환 중 유지됨 |
| GTK 3 · GTK 4 · libadwaita | 시스템 파일 선택기 등은 대화상자 제공자가 그림. GTK 3 앱의 컨트롤은 별도의 [GTK 3 스타일](../gtk3/README.ko.md) 참조 | 브라우저 색상 테마로 GTK 4·libadwaita 창과 시스템 대화상자를 바꾸는 기능은 제공하지 않음 |

공통 디자인 기준은 반경 16 논리 픽셀(작은 컨트롤은 짧은 변의 절반까지), 최소 터치 영역 48×48, 평상시 무테와 아래쪽 그림자, 누를 때 낮아지는 높이입니다. 브라우저 정적 테마에서 제어할 수 있는 항목은 위 표의 색상입니다. Firefox의 웹 콘텐츠 색상 모드는 시스템 설정을 따릅니다. Firefox의 선택 탭 선과 평상시 주소창·팝업 테두리는 각 바탕과 같은 색입니다. 가상 창에서 `Ctrl+L`로 주소창의 글자가 선택되고 2px 강조색 포커스가 나타났습니다. 새로고침 버튼에 포인터를 올리면 창 바탕색, 누르고 있으면 더 짙은 선택색이 표시됐습니다. Chromium의 키보드 포커스 표시는 자체 렌더러가 그립니다. 두 엔진의 반경, 터치 크기, 창·버튼·메뉴 그림자, 눌림 높이, 전환 시간, 한글 글꼴은 브라우저와 운영체제 설정에 따릅니다. 테마에는 별도 움직임이 없습니다. Firefox 시험 프로필에서 움직임 줄이기 선호가 브라우저와 웹페이지에 전달되는 것을 확인했습니다. 실제 터치, 센서 회전, 기기 설정과의 연동은 실기기 검사 대상입니다. [공통 디자인 수치](../../source/design.json)

브라우저 버전에 따라 보이는 위치가 다릅니다. 예를 들어 Firefox 157 이상은 선택 탭의 기본 그림자를 없앴고 일부 주소창 목록에 브라우저 고유 색을 사용합니다. Chromium은 가독성을 위해 주소창 바탕·상태색을 보정할 수 있습니다. [Mozilla 정적 테마](https://extensionworkshop.com/documentation/themes/static-themes/) · [Firefox 색상 항목](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/manifest.json/theme) · [Chrome 테마 형식](https://developer.chrome.com/docs/extensions/develop/ui/themes) · [Chromium 색상 키 목록](https://chromium.googlesource.com/chromium/src/+/HEAD/chrome/browser/themes/browser_theme_pack.cc)

실동작 시험에는 전용 가상 KWin의 Wayland 창과 별도 HOME·XDG·D-Bus·빈 프로필을 사용했습니다. Firefox는 Marionette, Chromium은 개발자 도구 프로토콜로 네 색을 등록하고 해제했습니다. 배포판 Chromium은 가로 1152×864와 세로 900×1200 출력에서 시험했습니다. 세로 시험에서는 네 색 모두 일반 페이지와 새 탭에 움직임 줄이기 선호가 전달됐습니다. 한국어 설정에서 **기본 테마 사용 → QT 사용**을 차례로 누르자 처음 KDE 색상이 복원됐습니다. 빌드와 적용은 일반 권한으로 오프라인에서 할 수 있습니다.
