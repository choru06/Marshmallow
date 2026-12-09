# PDF 검색: 레이아웃 독립 문구 및 물리 페이지 중복 제거

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. [Preview](https://support.apple.com/guide/preview/find-text-in-pdfs-prvw2014/mac), [Acrobat](https://helpx.adobe.com/acrobat/using/searching-pdfs.html), [GNOME Evince](https://teams.pages.gitlab.gnome.org/websites/help.gnome.org/evince/finding.html)는 단어·문구 검색을 제공한다. 이 PR은 문서상 기능을 비교했고 경쟁 제품의 런타임은 측정하지 않았다.

PDFium의 실제 줄 경계는 CRLF다. 기존 NFC/casefold만으로는 화면에서 줄이 바뀐 Blender asset 검색이 누락된다. 검색어와 원문 추출 텍스트의 Unicode 공백을 하나의 공백으로 접어 순서와 단어 경계를 보존한다. 이전 128자 한도는 축약 전 검사, OCR/하이픈 제거/다중 열 읽기 순서 재구성은 지원하지 않는다. 한 페이지 안에서 문단 경계도 공백으로 취급하므로 문단을 가로지르는 일치는 가능하다.

캐시 admission 실패 또는 캐시 없음에서도 같은 물리 페이지를 한 번만 추출하도록 소스→페이지→표시 인덱스로 묶는다. 추가 텍스트 캐시/핸들 보존 없이 결과 순서를 정렬한다. warm 경로, 문서 수명 및 예외 시 캐시 폐기는 유지한다.

## 검증

원격 main blob b0075e3a3d478d5279e4f443d52a6070065840e9과 로컬 파일 일치. CPython 3.13.5 실제 PDFium, 자체 생성한 3페이지 PDF, 신규 3/3 RED→GREEN. 200개 표시 페이지가 물리 페이지 3개를 반복하고 캐시 예산 0인 극단적 시나리오: 5 warmup+101 A/B 교차 표본, p50/p95 기존 5.603/6.295 ms → 후보 0.859/1.073 ms. 전체 결과 동일. 이것은 일반 문서나 Qt 전체 응답 시간의 속도 향상 보장이 아니다.

전체 clone DNS 실패 및 PySide6 부재. 전체 CI와 GUI는 미검증, Draft로 제출. 재현: python3 -B -m unittest apps.native.tests.test_pdf_layout_search -v.
