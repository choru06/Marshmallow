# 마시멜로 밤 모드

딸기우유 밤은 코코아색 창에 크림색 글자를 얹고, 선택과 포커스에 딸기우유색을 씁니다. 크림·라벤더·민트도 같은 역할을 각자의 색으로 제공합니다. 기본 밝은 모드와 밤 모드에 동일한 여백, 글꼴, 모서리, 그림자·누름 동작을 사용합니다.

## Plasma에서 선택하기

패키지를 처음 설치할 때 `python3 manage.py install --apply`를 실행하면 네 가지 밤 색상과 창 장식이 색상·전역 테마 목록에 추가됩니다. 이전 베타의 설치 기록이 있으면 해당 설치의 변경 사항을 확인한 후 먼저 제거하고 새 버전을 설치합니다.

시스템 설정의 **색상 및 테마 → 전역 테마**에서 원하는 맛의 밤 테마를 선택하면 색상과 창 장식이 함께 바뀝니다. 색상만 바꾸려면 **색상**에서 같은 이름을 고르세요. 터미널에서는 다음과 같이 선택할 수 있습니다.

```sh
plasma-apply-lookandfeel -a org.marshmallow.strawberry.dark
plasma-apply-colorscheme MarshmallowStrawberryDark
```

첫 번째 명령은 전역 테마를 적용합니다. 두 번째 명령은 색상만 바꿀 때 사용합니다. 같은 맛의 밝은 테마는 `org.marshmallow.strawberry`이고 밝은 색상은 `MarshmallowStrawberry`입니다.

| 맛 | 전역 테마 ID | KDE 색상 스킴 |
| --- | --- | --- |
| 딸기우유 | `org.marshmallow.strawberry.dark` | `MarshmallowStrawberryDark` |
| 크림 | `org.marshmallow.cream.dark` | `MarshmallowCreamDark` |
| 라벤더 | `org.marshmallow.lavender.dark` | `MarshmallowLavenderDark` |
| 민트 | `org.marshmallow.mint.dark` | `MarshmallowMintDark` |

## 앱과 브라우저

- **Qt Widgets** 앱 하나에 밤 스타일을 입히려면 `python3 apps/run_app.py --flavour Strawberry --dark --run -- dolphin`을 사용합니다. 다른 창에서 이미 실행 중인 앱은 해당 인스턴스에서 열릴 수 있습니다.
- **GTK 3** 사용자 테마는 `touch_session.py install --gtk3 --apply`로 설치합니다. GTK 3의 어두운 변형을 요청하는 앱이 같은 테마의 `gtk-dark.css`를 읽습니다. 개별 실행은 `python3 apps/gtk3/run_app.py --flavour Strawberry --dark -- 앱이름` 또는 `GTK_THEME=Marshmallow-Strawberry:dark 앱이름`을 사용합니다.
- **Firefox·Chromium**은 `apps/browser/firefox/StrawberryDark` 또는 `apps/browser/chromium/StrawberryDark`의 정적 테마를 선택합니다. 크림·라벤더·민트는 폴더 이름의 맛을 바꿉니다. Firefox의 페이지 색상 선호는 시스템 설정을 따르며, 브라우저의 도구 모음·팝업·새 탭에 밤 색상을 적용합니다. [브라우저별 설치와 해제](../../apps/browser/README.ko.md)

## 대비와 확인 범위

아래 값은 밤 색상 스킴의 8개 영역에서 기본·대체 배경 각각과 글자의 sRGB 상대 휘도를 비교한 최솟값입니다. 합성 그림자와 배경화면은 배경 값에서 제외했습니다. [공통 밤 팔레트](../../source/dark-palettes.json)

| 맛 | 기본 글자 | 보조 글자 | 링크·포커스 |
| --- | ---: | ---: | ---: |
| 딸기우유 | 8.61:1 | 5.35:1 | 5.31:1 |
| 크림 | 8.13:1 | 5.17:1 | 5.83:1 |
| 라벤더 | 7.94:1 | 5.20:1 | 5.26:1 |
| 민트 | 7.86:1 | 5.25:1 | 5.60:1 |

네 색상을 격리된 Plasma 설정에 차례로 적용해 KSvg가 그린 패널·팝업·도움말의 색과 Qt Widgets 실제 렌더를 확인했습니다. GTK 3.24에서는 각 맛을 실제 테마 로더로 열어 창·본문·카드·강조색을 대조했습니다.

Firefox와 Chromium의 독립된 시험 프로필에서 네 가지 밤 테마를 각각 등록한 뒤 해제했습니다. Firefox의 도구 모음·주소창·팝업 색과 Chromium의 창 프레임·도구 모음 캡처 색은 해당 팔레트와 일치했습니다. Chromium이 자체 보정하는 주소창 색은 픽셀 일치 항목에서 제외했습니다.
