# 나눔스퀘어라운드

마시멜로는 둥근 한글 글꼴로 네이버의 **나눔스퀘어라운드**를 제공합니다. 가는 획 끝이 둥글고 글자 안쪽에 여백이 있어, 작은 앱 이름과 설정 문구에는 Regular를 쓰고 제목이나 선택 항목에는 Bold를 쓸 수 있습니다. [네이버 공식 서체 소개](https://campaign.naver.com/nanumsquare_neo/)

| 원본 파일 | Qt 패밀리 | 굵기 |
| --- | --- | --- |
| `NanumSquareRoundR.ttf` | `NanumSquareRound` | Regular · 400 |
| `NanumSquareRoundB.ttf` | `NanumSquareRound` | Bold · 700 |

## 14px와 16px에서의 모습

![Qt에서 14px와 16px의 Regular와 Bold로 렌더한 한글 메뉴](Korean-14-16.png)

Qt 6.12.1에서 두 TTF를 직접 등록해 1배율로 그렸습니다. 한글·영문·숫자를 조판할 때 네 표본 모두 지정한 크기와 굵기를 사용했습니다. Fontconfig에서도 두 굵기를 구분했고, 두 파일 모두 현대 한글 완성형 11,172음절을 포함합니다.

## 원본과 배포 조건

네이버 공식 나눔스퀘어 시리즈 페이지에서 배포하는 ZIP의 `NanumFontSetup_TTF_SQUARE_ROUND` 폴더에서 두 파일을 그대로 복사했습니다. 글꼴 내부의 버전은 1.000이며 2017년 NAVER Corporation 저작권과 Sandoll Communications 제작 표기가 들어 있습니다. [네이버 배포 ZIP](https://campaign.naver.com/nanumsquare_neo/download/NaverNanumSquareRound.zip)

네이버는 SIL Open Font License 1.1에 따라 나눔스퀘어라운드의 소프트웨어 번들 배포를 허용합니다. 동봉한 텍스트에는 네이버의 저작권 안내, 영문 라이선스 전문과 한국어 번역이 들어 있습니다. [공식 라이선스 안내](https://help.naver.com/service/30016/contents/18088?lang=ko&osType=PC) · [동봉한 라이선스 전문](LICENSE-NanumSquareRound.txt)

배포 ZIP의 SHA-256은 `8e9d2290d03eee8f264f14fccc51a7bac6122b3e9fdd25bd45f174928c8e2b7c`입니다. 이 폴더에서 `sha256sum -c SHA256SUMS`로 두 글꼴과 라이선스 파일을 확인할 수 있습니다. [파일별 SHA-256](SHA256SUMS)
