# 서체와 이미지 출처 · Credits and licenses

## Gregorian 날짜 변환 · Howard Hinnant/date

`companion-shell/CivilDate.js`의 `dayNumber`와 `fromDayNumber`는 [date v3.0.3의 고정 헤더](https://github.com/HowardHinnant/date/blob/5bdb7e6f31fac909c090a46dbd9fea27b6e609a4/include/date/date.h)의 MIT Gregorian 알고리즘을 JavaScript로 옮겼습니다. Copyright (c) 2015–2017 Howard Hinnant 및 해당 헤더의 모든 공동 저자 고지와 MIT 전문은 CivilDate.js에 포함합니다. 2026-12-09 변경: Math.floor, 공개 범위 검증 및 기존 반환 계약 보존. [연구 및 검증](docs/research/MIT-CIVIL-CONVERSION.ko.md). 2026-12-10: `CalendarGrid.js`에서 기존 dayNumber/weekdayNumber를 재사용해 연속 월 셀 선택 인덱스를 직접 계산합니다. 새 외부 코드 복제 없음. [검증](docs/research/MIT-CALENDAR-DAY-INDEX.ko.md).

## 개발 에이전트 스킬 · Development agent skills

`.agents/skills/`에는 Qt 공식 `TheQtCompanyRnD/agent-skills`의 QML 작성·테스트·UI 설계·프로파일링·코드 리뷰 스킬 5개(BSD-3-Clause, Copyright 2026 The Qt Company Ltd.), `obra/superpowers`의 디버깅·TDD·완료 검증 스킬 3개(MIT, Copyright 2025 Jesse Vincent), `apollographql/skills`의 Rust 지침 1개(MIT, Copyright 2024 Apollo Graph, Inc.), `emilkowalski/skills`의 디자인·모션 감사/리뷰 스킬 3개(MIT, Copyright Emil Kowalski), `heydamir/unslop`의 화면 점검 스킬 1개(CC BY 4.0, Copyright Damir Sokolovsky)까지 총 **13개** 스킬을 포함합니다. 각 스킬에 원본 라이선스 고지를 동봉했습니다. 프로젝트 경로·도구 호환성을 위한 변경, 고정 커밋, 스킬별 변경일과 원본·설치본 SHA-256은 [스킬 안내](.agents/README.ko.md)와 [잠금 파일](.agents/skills.lock.json)에 기록합니다. `.claude/skills/`와 `.agent/skills/`의 링크는 이 파일들을 공유합니다. [Qt 원본](https://github.com/TheQtCompanyRnD/agent-skills) · [Superpowers 원본](https://github.com/obra/superpowers) · [Apollo 원본](https://github.com/apollographql/skills) · [Emil Kowalski 원본](https://github.com/emilkowalski/skills) · [unslop 원본](https://github.com/heydamir/unslop)

## SUIT Variable

`typography/SUIT-Variable.ttf`는 SUIT v2.0.5에서 가져온 원본 글꼴입니다. Copyright (c) 2022, SUNN. “SUIT”는 예약된 글꼴 이름입니다. 글꼴을 재배포할 때는 동봉한 저작권 고지와 SIL Open Font License 1.1 원문을 함께 제공하세요. [SUIT 원본 파일 / Upstream font](https://github.com/sun-typeface/SUIT/blob/55118d981336d8fce005eb62888c12c0568ef7b0/fonts/variable/ttf/SUIT-Variable.ttf) · [동봉한 라이선스 / Bundled license](typography/OFL-SUIT.txt)

SHA-256 `12e1fea375d27869a686d7432c1e6a38154d394994f5d82ace24f36a7db68333`

## 나눔스퀘어라운드 · NanumSquareRound

`typography/rounded/NanumSquareRoundR.ttf`와 `NanumSquareRoundB.ttf`는 네이버 나눔스퀘어라운드 Regular·Bold 원본입니다. 배포 ZIP 안의 두 파일 경로는 `NaverNanumSquareRound/NanumFontSetup_TTF_SQUARE_ROUND/`입니다. 배포본의 `typography/rounded/Korean-14-16.png`는 두 글꼴로 그린 14·16픽셀 견본입니다. Copyright (c) 2010, NAVER Corporation. 공식 고지는 네이버와 네이버문화재단의 권리, 예약 이름 NanumSquareRound, SIL Open Font License 1.1을 명시합니다. [네이버 원본 ZIP](https://campaign.naver.com/nanumsquare_neo/download/NaverNanumSquareRound.zip) · [동봉한 라이선스](typography/rounded/LICENSE-NanumSquareRound.txt) · [파일별 SHA-256](typography/rounded/SHA256SUMS)

## Microsoft Fluent UI System Icons

선택형 셸은 배포 폴더의 `companion-shell/icons/`에서 Microsoft Fluent UI System Icons의 24 Filled SVG 16개를 읽습니다. Copyright (c) 2020 Microsoft Corporation. MIT License. 동봉한 출처 목록에 각 원본 파일명, 업스트림 커밋, SHA-256을 기록했습니다. [공식 저장소 / Upstream](https://github.com/microsoft/fluentui-system-icons) · [동봉한 MIT 고지](companion-shell/icons/LICENSE.txt) · [파일별 출처](companion-shell/icons/sources.json)

## fast-deep-equal · JSON 설정 비교

`companion-shell/JsonValueEqual.js`는 [fast-deep-equal의 reverse own-key loop](https://github.com/epoberezkin/fast-deep-equal/blob/a8e7172b6c411ec320d6045fd4afbd2abc1b4bde/src/index.jst)를 마시멜로의 JSON 비교 규칙에 맞게 이식했습니다. Copyright (c) 2017 Evgeny Poberezkin, [MIT](https://github.com/epoberezkin/fast-deep-equal/blob/a8e7172b6c411ec320d6045fd4afbd2abc1b4bde/LICENSE). 원문 고지는 배포 JS 파일에 포함됩니다. 생성자와 사용자 정의 변환 메서드를 호출하지 않으며 npm 의존성은 없습니다. [변경 및 검증 기록](docs/research/FAST-DEEP-EQUAL-SETTINGS.ko.md).

## 디자인 검토 · Design credit

**unslop** by **Damir Sokolovsky** (@heydamir) is licensed under Creative Commons Attribution 4.0 International. 마시멜로는 이 지침의 글자·표면·움직임 검토 방식을 한글과 터치 중심의 Plasma 환경에 맞춰 적용했습니다. [작가의 원본 / Original](https://heydamir.design/unslop) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## Unicode 텍스트 순회 · unicode-segmenter

`companion-shell/TextTools.js`의 UTF-16 cursor는 [unicode-segmenter 고정 소스](https://github.com/cometkim/unicode-segmenter/blob/5d3c7380a85bf518cb9937427926c27a2159313d/src/grapheme.js)의 MIT countGraphemes 순회를 변형했습니다. Copyright (c) 2024 Hyeseong Kim, MIT 전문은 해당 JS에 포함합니다. 2026-12-09 변경: 통계·byte count cursor, 기존 Unicode 16 규칙 유지 및 ECMAScript 공백 판정. [검증 기록](docs/research/MIT-TEXT-CURSOR.ko.md).

## 그림과 캡처 · Artwork and screenshots

| 파일 / Files | 출처와 적용 범위 / Origin and terms |
| --- | --- |
| `art/`의 Strawberry·Cream·Lavender·Mint SVG, `data/wallpapers/*/contents/images/*.png` | 마시멜로 기여자가 그린 네 가지 벽지와 그 PNG 출력물. CC0-1.0. |
| `art/Marshmallow.png`, `data/plasma/look-and-feel/*/contents/previews/preview.png` | 같은 벽지에 프로젝트에서 그린 상태 표시와 독 아이콘을 얹은 시안. CC0-1.0. |
| `data/icons/MarshmallowPaper/`, `data/icons/hicolor/scalable/apps/org.marshmallow.launcher.svg`, `art/Icons.png` | 마시멜로의 종이 아이콘과 얼굴 실행 아이콘, 그 견본. MIT. Paper 테마는 빠진 이름을 시스템의 Breeze·hicolor에서 찾습니다. |
| `data/aurorae/themes/MarshmallowTouch*/`, `apps/styles/assets/*/*.png` | 프로젝트 생성기가 그린 창 장식, 창 버튼, Qt 표면 및 아래쪽 그림자. MIT. |
| `art/Native-Frames.png`, `art/App-Styles.png` | 각각 KDE의 KSvg로 렌더한 마시멜로 프레임, Qt Widgets로 렌더한 프로젝트 예제 앱. 프레임·스타일·예제 내용에는 MIT가 적용됩니다. |
| `art/Native-Landscape.png`, `art/Native-Portrait.png` | 격리된 KDE Plasma 세션을 캡처한 화면. 벽지는 CC0-1.0, 마시멜로 실행 아이콘은 MIT이며 설치된 프로그램의 아이콘도 보입니다. |
| `art/Type-Korean.png` | SUIT·Pretendard·Wanted Sans 세 글꼴로 고정된 견본 문구를 그린 이미지. 세 글꼴 모두 OFL-1.1이며 Pretendard와 Wanted Sans는 이 견본에서만 사용했습니다. [글꼴별 제작자·공식 원본](typography/README.ko.md) |
| `art/Aurorae-Native.png`, `art/Dolphin.png`, `art/Workspace.png` | 시험 세션의 예제 창, 파일 관리자와 시험용 폴더. 프로젝트의 창 장식·스타일은 MIT이고 KDE의 파일·도구 아이콘은 해당 제작자의 자료입니다. |
| `art/Touch-Apps.png`, `art/Touch-QuickSettings.png`, `art/Touch-Windows.png` | 선택형 셸, 기기 설정 및 시험용 창 목록. 화면에는 셸에서 쓰는 Fluent UI 아이콘과 설치된 앱의 아이콘이 함께 나타납니다. |
| `apps/gtk3/preview-landscape.png`, `apps/gtk3/preview-portrait.png` | GTK 3로 그린 마시멜로 예제 메모장. 예제 내용과 스타일은 MIT이며, GTK의 기본 아이콘은 GNOME 및 해당 제작자의 자료입니다. [GNOME Adwaita Icons](https://gitlab.gnome.org/GNOME/adwaita-icon-theme) |
| `art/App-Lab.png` | 실제 Qt offscreen 실험실 화면과 설치된 Inkscape의 원본 로고로 생성한 스타일 견본. Inkscape 이름·로고는 해당 제작자의 자료이며, 원본 아이콘 파일은 배포하지 않습니다. [Inkscape](https://inkscape.org/) |
| `art/Weather-Scenes.png`, `art/Weather-Settings.png` | 프로젝트의 Qt Quick 날씨 장면과 예시 날씨를 주입한 offscreen 설정 화면. 장면 코드는 MIT이며, 캡처의 기온·지역은 시연용입니다. |

시스템 트레이와 Dolphin 등에서 보이는 KDE 아이콘에는 KDE 및 각 아이콘 제작자의 권리가 적용됩니다. 검증 환경의 Breeze Icons 6.32 패키지는 구성 파일에 따라 LGPL-3.0-or-later와 LGPL-2.1-only를 기재합니다. 독에 보이는 ChatGPT 앱의 OpenAI 로고는 OpenAI의 상표입니다. 앱 보관함에서 보이는 Claude, Firefox, NAVER Whale, CachyOS 등 설치된 앱의 이름·로고도 각 권리자의 자료입니다. [KDE Breeze Icons](https://invent.kde.org/frameworks/breeze-icons) · [OpenAI 브랜드 안내](https://openai.com/brand/)

네 가지 벽지를 모은 디자인 시안의 한글은 시스템에 설치된 Noto Sans CJK KR로 그렸습니다. Noto CJK는 SIL Open Font License 1.1을 따릅니다. [Noto CJK](https://github.com/notofonts/noto-cjk)

KDE Plasma, KWin, KSvg, Qt와 Quickshell은 시스템이 제공하는 실행·렌더링 구성 요소입니다. GTK 3 테마는 설치된 GTK의 Adwaita CSS를 불러옵니다. Firefox·Chromium용 테마는 프로젝트 팔레트에서 생성한 색상 매니페스트입니다. [GTK 스타일 원본](apps/gtk3/gtk.css.in) · [브라우저 테마 생성기](apps/browser/build.py) · [마시멜로의 MIT·CC0 원문 / Project licenses](LICENSE)

날씨 자료는 사용자가 지역을 선택하고 기능을 켰을 때 Open-Meteo에서 가져옵니다. Open-Meteo 자료의 CC BY 4.0 출처 표기와 API 사용 조건은 서비스 정책을 따릅니다. 지역 검색은 GeoNames 자료를 사용하는 Open-Meteo Geocoding API입니다. 무료 공개 API는 비상업 용도에 제공되며 상업적 배포·운영은 별도 서비스 조건을 확인해야 합니다. 앱 화면과 사용 안내에 제공자를 표시합니다. [Open-Meteo 라이선스](https://open-meteo.com/en/licence) · [API 조건](https://open-meteo.com/en/terms) · [지역 검색](https://open-meteo.com/en/docs/geocoding-api)

활성 창의 최대화·전체화면 상태를 읽는 두 QML 파일은 각 파일의 표시대로 Apache-2.0을 사용합니다. [해당 파일과 라이선스](companion-shell/window-state/LICENSE.txt)

## 세그먼트 contact 교차 · three.js Ray

`companion-shell/SegmentGeometry.js`의 contact-cell 추정은 [three.js Ray.intersectSphere](https://github.com/mrdoob/three.js/blob/0af9729d0c143a86a1d725d6e2c3ad83301f3f34/src/math/Ray.js)의 MIT 투영식을 변형했습니다. Copyright © 2010–2025 three.js authors; MIT 전문은 해당 JS 파일에 포함합니다. 2026-12-09 변경: 비정규화 2D ray, rounded-rectangle branch, 원본 predicate 검증 및 12단계 fallback. [검증 기록](docs/research/MIT-SEGMENT-CONTACT-RAY.ko.md).

## 독립 세션 Rust 데몬 의존성 (`companion-shell/standalone/rust/`)

MIT 라이선스의 `marshmallow-daemon`은 `companion-shell/standalone/rust/Cargo.toml`과 `Cargo.lock`에 고정된 다음 Rust 크레이트를 직접 의존성으로 사용합니다(세부 전이 의존성·원문 라이선스는 `Cargo.lock` 기준): `serde_json`, `zbus`, `tokio`, `futures-util`, `wayland-client`, `wayland-scanner`, `wayland-backend`, `wayland-protocols`, `wayland-protocols-plasma`, `wayland-protocols-wlr`, `png`, `image`, `roxmltree`, `unicode-normalization`, `caseless`, `flate2`, `ruzstd`.

`protocols/virtual-keyboard-unstable-v1.xml`은 업스트림 virtual-keyboard-unstable-v1 프로토콜(Copyright 2008-2011 Kristian Høgsberg, 2010-2013 Intel Corporation, 2012-2013 Collabora, Ltd., 2018 Purism SPC, MIT)의 와이어 형식만 따라 새로 쓴 파일입니다. 인터페이스·요청·인자·열거형의 이름, 순서와 타입은 업스트림과 같고 설명문은 업스트림 원문이 아닙니다. `marshmallow-daemon --virtual-keyboard`가 이 파일에서 클라이언트 코드를 생성합니다.

## 마시멜로 컴포지터 · Marshmallow compositor (GPL-3.0-or-later)

`compositor/`(전용 Wayland 컴포지터, 0단계)만 GPL-3.0-or-later이며 전문은 [compositor/LICENSE](compositor/LICENSE)에 있습니다. 셸·데몬·앱과 나머지 저장소는 MIT입니다. 두 부분은 별도 프로세스로 Wayland 프로토콜을 통해서만 연결되고 서로의 코드를 포함하지 않습니다. 컴포지터는 [Smithay](https://github.com/Smithay/smithay) 0.7(MIT, Copyright (c) 2017 Victor Berger and Victoria Brekenfeld)을 라이브러리로 쓰고, Smithay v0.7.0의 예제 anvil·smallvil 코드 일부를 고쳐 포함합니다. 파일별 출처·변경 내용과 Smithay MIT 원문은 [compositor/PROVENANCE.md](compositor/PROVENANCE.md)에 있습니다. 설치 번들(`touch_session.py`)은 `compositor/`를 배포하지 않습니다. [설계와 규칙](docs/COMPOSITOR.ko.md)

## stb_image · Paeth predictor

`apps/native/files_png_preview.py`의 Paeth 필터 threshold 판정은 [stb_image.h](
https://github.com/nothings/stb/blob/5c205738c191bcb0abc65c4febfa9bd25ff35234/stb_image.h#L4657-L4668)의 C 구현을 Python으로 이식했습니다. Copyright (c) 2017 Sean Barrett, [선택 A MIT](https://github.com/nothings/stb/blob/5c205738c191bcb0abc65c4febfa9bd25ff35234/LICENSE). 원문 고지는 배포 Python 파일에 포함되며 전체 라이브러리 의존성은 없습니다. 고정 커밋과 변경·시험 기록은 [연구 문서](docs/research/STB-PAETH-PREVIEW.ko.md)에 있습니다. 균일한 이전 행에서 Paeth가 Sub와 동치인 경우를 추가 활용하는 자체 최적화는 [후속 연구](docs/research/PNG-PAETH-UNIFORM-PREDECESSOR.ko.md)에 기록했습니다.

## CAM16/HCT color science

`companion-shell/cam16_hct.py` adapts the CAM16 equations, default viewing conditions and sRGB matrices from [Material Color Utilities](https://github.com/material-foundation/material-color-utilities) (Copyright 2021 Google LLC, Apache-2.0). The Python gamut solver uses bounded Newton/chroma searches rather than the upstream boundary solver. `companion-shell/standalone/rust/src/cam16.rs` is the same adaptation in Rust, also Apache-2.0. [Bundled Apache-2.0 license](companion-shell/colorize/LICENSE.txt).

## Bézier 역산 · BezierEasing

`companion-shell/motion.js`의 `splineSlope`는 [gre/bezier-easing v2.1.0](https://github.com/gre/bezier-easing/blob/b9f7a8b623c00ecdbf304c2d542adfa9e5c63872/src/index.js)의 cubic Horner polynomial 및 Newton-Raphson 역산을 변형합니다. Copyright (c) 2014 Gaëtan Renaudeau, MIT ([원본 LICENSE](https://github.com/gre/bezier-easing/blob/b9f7a8b623c00ecdbf304c2d542adfa9e5c63872/LICENSE)). MIT 전문은 실제 배포되는 motion.js 안에 동봉합니다. 구간 정규화·조건 제한·6회 이하 시도·원래 32회 bisection 셀 검증 및 fallback을 추가했고 sample table과 모듈 의존성은 도입하지 않았습니다. 2026-12-09 변경 및 비교: [연구 기록](docs/research/MIT-BEZIER-INVERSION.ko.md).

## Fuzzysort 문자 마스크

`companion-shell/LauncherLogic.js`의 `searchLetterMask` 및 문자 존재 검사는 [Fuzzysort v4.0.2](https://github.com/farzher/fuzzysort/blob/ac4d42ec894a2125d78802ec9b5e74e43518d0fc/fuzzysort.js)의 `lowerInfoRemapped` bitflags를 변형합니다. Copyright (c) 2018 Stephen Kamenar, MIT. [원본 LICENSE](https://github.com/farzher/fuzzysort/blob/ac4d42ec894a2125d78802ec9b5e74e43518d0fc/LICENSE) 전문을 LauncherLogic.js 안에 동봉합니다. 기존 정규화 결과의 lowercase ASCII 문자만 사용하며 `TasksLogic.js`에서 공유합니다. 별도 패키지·점수 계산·remap·전역 인덱스를 이식하지 않았습니다. 2026-12-09 변경·측정: [연구 기록](docs/research/MIT-SEARCH-LETTER-MASK.ko.md).

## 포커스 사각형 교차 · three.js Box2

`companion-shell/FocusGeometry.js`의 사각형 클리핑 fast path는 [three.js r180 Box2](https://github.com/mrdoob/three.js/blob/0af9729d0c143a86a1d725d6e2c3ad83301f3f34/src/math/Box2.js)의 min/max 교차 및 containment를 QML 스칼라 좌표에 맞게 변형했습니다. Copyright © 2010-2025 three.js authors, MIT 전문은 해당 JS 파일에 포함합니다. 2026-12-09 변경: 정확한 축 정렬 확인, 양의 면적 계약과 기존 polygon fallback. [연구 및 검증](docs/research/MIT-FOCUS-RECT-CLIP.ko.md).

## 리스트 모델 LIS · Vue core

`companion-shell/ListSync.js`의 tail append 경로는 [Vue v3.5.26 getSequence](https://github.com/vuejs/core/blob/c68bebfa6da687c2f734dac1aa2c5b51126c3ff0/packages/runtime-core/src/renderer.ts)의 MIT 구현을 변형합니다. Copyright (c) 2018-present, Yuxi (Evan) You and Vue contributors. MIT 전문은 ListSync.js에 동봉합니다. 2026-12-09 변경: 숫자 tail position, 기존 lower-bound/row identity 유지. [검증 기록](docs/research/MIT-LIST-LIS.ko.md).

## HEX 색상 변환 · @kurkle/color

`companion-shell/ThemeCatalog.js`의 nibble lookup 및 byte 분리는 [@kurkle/color 고정 소스](https://github.com/kurkle/color/blob/83b07109628a774bed2728084db9f1340a9c23e7/src/hex.ts)를 변형했습니다. Copyright (c) 2018-2024 Jukka Kurkela, [MIT](https://github.com/kurkle/color/blob/83b07109628a774bed2728084db9f1340a9c23e7/LICENSE) 전문은 해당 JS에 동봉합니다. 2026-12-10 변경: 6자리 RGB 검증, clamp/round/NaN 계약 유지, 신규 의존성 없음. [연구 및 검증](docs/research/MIT-HEX-NIBBLES.ko.md).

## 고정 배경 대비 탐색 · Lodash

`companion-shell/ThemeCatalog.js`의 `nextFixedStep`은 [Lodash baseSortedIndexBy](https://github.com/lodash/lodash/blob/2b5e6f7399a7b48005140b5d5c6bc6c0e62919a8/lodash.js)의 lower-bound loop를 변형합니다. Copyright OpenJS Foundation and other contributors; Underscore.js copyright Jeremy Ashkenas, DocumentCloud and Investigative Reporters & Editors. [MIT 원문](https://github.com/lodash/lodash/blob/2b5e6f7399a7b48005140b5d5c6bc6c0e62919a8/LICENSE)은 해당 JS에 포함합니다. 2026-12-10 변경: implicit RGB step, 동일 ratio predicate, 고정 배경 실패 구간만 탐색, 동적 배경 기존 검사 유지. [연구 및 검증](docs/research/MIT-CONTRAST-LOWER-BOUND.ko.md).
