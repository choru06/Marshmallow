# 마시멜로의 한글 글꼴

딸기우유 셸의 기본 글꼴은 **네이버 나눔스퀘어라운드**다. 촘촘한 본문에는 **SUIT Variable v2.0.5**를 대안으로 쓴다. 둥근 기본 글꼴의 보통·굵은 글씨 원본과 라이선스는 함께 묶었다. [나눔스퀘어라운드 원본·라이선스](rounded/README.ko.md) · [둥근 글꼴의 14·16px 견본](rounded/Korean-14-16.png)

아래 견본은 SUIT·Pretendard·Wanted Sans를 같은 조건에서 비교한다. 16px 본문과 14px 버튼의 너비는 세 후보가 같았다. SUIT는 파일이 가장 작았고, 한글과 영문이 섞인 긴 창 제목에서는 한 글자를 더 보여 줬다. [Qt 한글 견본을 원본 크기로 보기](../art/Type-Korean.png)

## 작은 글자에서 보이는 차이

Qt 6.12.1의 같은 화면에 본문은 16px·굵기 400, 날짜와 숫자·창 제목은 14px·400, 버튼은 14px·600으로 그렸다. 화면 배율은 1배이며 이미지의 한 픽셀이 한 논리 픽셀이다. 아래 값은 Qt가 한 줄을 조판할 때 차지한 너비다.

| 글꼴 | 원본 TTF 크기 | 본문 첫 줄 | 날짜와 시각 | 긴 창 제목 전체 |
| --- | ---: | ---: | ---: | ---: |
| SUIT Variable | 1,585,020바이트 | 146px | 132px | 373px |
| Pretendard Variable | 6,739,336바이트 | 146px | 137px | 385px |
| Wanted Sans Variable | 4,669,352바이트 | 146px | 137px | 385px |

본문 첫 줄은 ‘오전 열한 시, 다리 건너’, 날짜와 시각은 ‘12월 1일 화요일 · 18:04’다. ‘음소거 해제’는 세 글꼴 모두 63px로, 112 × 48px 버튼에서 좌우 여백이 같았다. 긴 창 제목을 232px에서 줄이면 SUIT는 ‘입력과 화…’, 다른 두 글꼴은 ‘입력과 …’에서 끝났다. 세 열은 같은 기준선과 24px 간격을 쓴다. 14px에서 세 글꼴 모두 `0`과 `ㅇ`의 속공간 하나, `%`의 속공간 둘이 유지됐다. 실제 ‘열린 창’ 목록은 16px로 두 줄까지 표시한다. [창 제목 표시 방식](../companion-shell/Windows.qml)

세 글꼴 모두 견본에 쓰인 73개 문자와 현대 한글 완성형 11,172자(가~힣)를 직접 지원했다. SUIT는 이 한글 화면을 가장 작은 파일로 표시한다. Pretendard는 일본어 앱 이름에 쓰이는 ‘あ’도 같은 글꼴로 그릴 수 있다. Wanted Sans는 두 파일의 중간 크기이며 Pretendard처럼 영문 문장부호 ‘—’를 갖췄다. 한자 ‘漢’은 세 파일 모두 기기의 대체 글꼴에 의존한다.

## 셸에서 글꼴을 읽는 방법

딸기우유·크림·라벤더·민트 모두 같은 글꼴 설정을 쓴다. 둥근 글꼴은 `typography/rounded/`에, SUIT는 `typography/SUIT-Variable.ttf`에 있다. 셸은 로컬 글꼴을 자기 프로세스에서 사용한다. 압축을 풀거나 폴더를 옮길 때는 `typography`와 `companion-shell`을 나란히 둔다. **제어 센터 → 모양과 움직임 → 글꼴 → 시스템 글꼴**을 누르면 Plasma에서 사용하던 글꼴로 돌아간다. 둥근 두 파일 중 하나를 읽지 못하면 SUIT를, SUIT도 없으면 시스템 글꼴을 쓴다. [셸의 글꼴 로더](../companion-shell/Config.qml) · [Qt FontLoader](https://doc.qt.io/qt-6/qml-qtquick-fontloader.html)

네트워크를 끈 전용 KWin에서 새 프로필의 첫 글꼴이 `NanumSquareRound`임을 확인했다. 시스템 글꼴을 고르고 셸을 다시 실행해도 선택이 유지됐고, SUIT로 바꾸면 실제 텍스트의 글꼴이 `SUIT Variable`로 바뀌었다. 동봉한 글꼴을 모두 뺀 시험본은 시스템 글꼴로 표시됐다. 이 설정은 동반 셸에 적용된다. 기본 Plasma 패널과 다른 앱은 각자의 글꼴 설정을 따른다.

SUIT 파일의 가변 굵기 축(`wght`) 기본값은 100이다. Qt 6.12.1에서 16px 본문에 `Font.Normal`, 15px 버튼에 `Font.DemiBold`만 지정하면 둘 다 실제 획은 100으로 그려졌다. SUIT를 쓸 때 `font.variableAxes`의 `wght`를 각각 400·600으로 지정하자 실제 획도 그 굵기가 됐다. 시스템 글꼴로 바꾸면 해당 글꼴의 굵기 설정을 따른다.

비교 견본은 시스템 글꼴 폴더를 제외한 환경에서 세 TTF를 각각 `QFontDatabase::addApplicationFont`로 등록해 그렸다. 글꼴 대체를 끄고 각 글줄이 원본 파일의 글리프를 쓰는지, FreeType이 실제로 400과 600 굵기를 그리는지 확인했다. 세 비교 후보 중 SUIT 원본을 배포본에 담았고, Pretendard와 Wanted Sans는 견본 제작에만 썼다. [Qt의 앱 전용 글꼴 등록](https://doc.qt.io/qt-6/qfontdatabase.html#addApplicationFont)

## 비교한 세 글꼴의 원본과 저작권

태그는 제작자가 공개한 배포 버전, TTF 버전은 실제 파일 안의 표기다. 세 글꼴의 라이선스는 SIL Open Font License 1.1이다. 아래 저작권 표기는 각 배포본의 라이선스 원문을 따랐다.

| 글꼴 | 배포 태그 / TTF 버전 | 저작권 표기 | 공식 원본과 라이선스 |
| --- | --- | --- | --- |
| SUIT | v2.0.5 / 2.040 | © 2022 SUNN · 예약 이름 SUIT | [원본 TTF](https://github.com/sun-typeface/SUIT/blob/55118d981336d8fce005eb62888c12c0568ef7b0/fonts/variable/ttf/SUIT-Variable.ttf) · [동봉한 OFL](OFL-SUIT.txt) |
| Pretendard | v1.3.9 / 1.309 | © 2021 Kil Hyung-jin · 예약 이름 Pretendard | [원본 TTF](https://github.com/orioncactus/pretendard/blob/5c41199ea0024a9e0b2cb31735265056e5472d76/packages/pretendard/dist/public/variable/PretendardVariable.ttf) · [OFL](https://github.com/orioncactus/pretendard/blob/5c41199ea0024a9e0b2cb31735265056e5472d76/LICENSE) |
| Wanted Sans | v1.0.3 / 1.003 | © 2024 The Wanted Sans Project Authors | [원본 TTF](https://github.com/wanteddev/wanted-sans/blob/f4f2f8fd93c19f1399cf5a7d17d05bb4b103ac14/packages/wanted-sans/fonts/variable/WantedSansVariable.ttf) · [OFL](https://github.com/wanteddev/wanted-sans/blob/f4f2f8fd93c19f1399cf5a7d17d05bb4b103ac14/OFL.txt) |

동봉한 SUIT의 SHA-256은 `12e1fea375d27869a686d7432c1e6a38154d394994f5d82ace24f36a7db68333`이다. TTF와 OFL 모두 공식 배포 원본과 바이트 단위로 일치한다.
