# PDF 반복 검색의 PDFium 텍스트 추출 재사용

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 이전에는 검색마다 모든 페이지의 PDFium 문서/페이지/텍스트 핸들 생성 및 정규화, 전역 renderer lock 경합. 변경은 PDF 창별 immutable documents tuple identity + source/number 키로 정규화된 순수 문자열만 최대 200개/8MiB accounting budget 보관. cache hit는 PDFium 및 lock을 사용하지 않음. layout 순서·회전·중복 페이지에서 현재 view index 기준 결과, 새로운 문서/검색 지움/종료/실패 시 clear. 대형 문서 budget 초과 페이지는 재추출, 무제한 메모리 금지. 기존 200,000자/page limit 및 query limit 유지. 신규 의존성 없음. 같은 문서 tuple은 원본 bytes가 이미 window/history에 의해 유지되며 live handle은 저장하지 않는다. 8MiB는 추정 캐시 항목 계정 상한이며 전체 프로세스 RSS 상한 아님.

## 실제 검증 (isolated exact function blocks, local PDFium 5.8.0)
FNV-1a baseline 1050 chars d704d4fa / candidate 3073 chars a03f0635. 200페이지 (120+80), ReportLab 생성 PDF, 페이지당 42줄, 7회 교차 측정 + warmup:
- 최초 검색 median 154.565 → 153.217 ms (거의 동일)
- 재검색 median 147.856 → 0.150 ms (약 986배: 이 합성 fixture의 warm 검색 함수만, UI/전체 앱 아님)
- 30 differential queries including reordered/rotated/duplicate pages; same results, actual PdfDocument calls denied on warm hit, replacement/cap/failure passed.
- raw baseline cold [140.950,143.717,154.565,166.614,161.589,147.585,176.514]; new [153.217,147.920,146.254,165.336,164.138,144.343,178.369] ms.
- raw baseline warm [147.856,155.692,148.652,151.344,143.096,146.219,142.428]; new [0.135,0.303,0.143,0.146,0.150,0.153,0.152] ms.
Qt/PySide6 unavailable, no complete checkout due DNS. Added real PDFium regression tests + separate dependency-free PDF fixture benchmark (`python -m apps.native.tests.benchmark_pdf_search`), not the exact same ReportLab workload. Native-pdf CI integration and UI runtime needed. #1295 render cache and #1332 search navigation touch host; integrate both changes rather than overwrite.

## Wave 4B 통합 검증 (2026-12-09)

HEAD #1252는 이미 bounded LRU와 warm search의 PDFium lock 회피를 제공한다. 기존 PdfTextCache의 LRU/API 및 회귀를 유지하고, 창의 SearchCache에는 키·문자열·항목 overhead를 포함한 8MiB admission 계정과 scan 중 무축출 정책을 적용했다. 두 정책은 같은 search_pages 경로를 사용하며, 중복 source/page 재사용과 실패/빈 검색 초기화도 공유한다. #1295 PageRenderCache와 #1234 FutureDelivery를 보존했다. searchChanged 재진입으로 새 worker가 시작되면 그 캐시를 수정하지 않도록 회귀를 추가했다. #1332의 현재 페이지 기준 검색 탐색과 #1365의 범위 초안 검증/개수 표시를 함께 검증했다.

WSL CPython 3.12.3/Qt 6.12.1: test_pdf*.py 17개 통과, QML 경고 없음. 실제 PDFium 중복 페이지 회귀는 HEAD search_pages에서 4회 추출로 실패하고 통합본에서 2회로 통과했으며, warm 검색은 PDFium lock에 들어가지 않는 것도 검증했다. 제공 benchmark의 cache=None 대비 SearchCache warm 중앙값 31.500/0.067ms, cold 30.396/31.252ms. 이는 미캐시 대비 재사용 효과이며 이미 캐시가 있는 HEAD 대비 가속 수치가 아니다.


## Warm duplicate-page membership reuse (2026-12-10)

기준 `4b3b9bbfd13fa006c166804aba5b97acb65d2b2f`, pdf_core.py blob `55383317353d9f830c6a16223d1281d63eb0588e`. #1341의 cold duplicate extraction reuse를 보존하면서 cache-hit 경로의 substring membership만 물리적 페이지(source, number)당 1회로 줄인다. 쿼리 내부 boolean dictionary는 매 검색마다 폐기되며 기존 MAX_PAGES(200) 레이아웃 상한 내에 있다. 원본 cache.get 호출 순서를 그대로 유지하여 PdfTextCache LRU도 변경하지 않는다. miss, partial admission, lock, Unicode normalization, layout index order, document identity와 검색 초기화는 기존 경로를 사용한다.

MIT [Lodash memoize](https://github.com/lodash/lodash/blob/2b5e6f7399a7b48005140b5d5c6bc6c0e62919a8/lodash.js) 및 [LICENSE](https://github.com/lodash/lodash/blob/2b5e6f7399a7b48005140b5d5c6bc6c0e62919a8/LICENSE)를 비교했다. 일반-purpose 함수 cache 대신 수명·키·값이 제한된 Python dict로 자체 구현하여 stale query와 무제한 cache를 피한다. 외부 코드 복제나 신규 dependency 없음.

### 검증

Python 3.13.5, 설치된 실제 pypdfium2. 원격 pdf_core.py의 시작부터 _CheckedPdfTarget 직전까지 7213 ASCII bytes(FNV-1a 62f0d333) 일치한 실제 모듈을 추출하여 실행했다. 실제 PDFium PDF fixture의 두 cache 클래스와 4 query: 200회 membership → 3회, 8/8 exact 결과. None/0-byte/partial/full/LRU cache의 무작위 duplicate/rotated layout·query 조합 전후 400회 실제 PDFium 비교 성공. 저장소 회귀 추가. 전체 repository/Qt CI는 제출 시점 미확인.

31회 paired warm synthetic benchmark, 200 layout slots (ms):

| 물리적 페이지 수 × chars | 기준 p50/p95 | 후보 p50/p95 |
|---|---|---|
| 1 × 199900 | 115.223660 / 120.112962 | 0.608797 / 0.698322 |
| 200 × 500 | 0.076435 / 0.098839 | 0.089715 / 0.114382 |
| 200 × 30000 | 17.230907 / 17.765212 | 17.098348 / 17.988098 |

첫 fixture의 약 189배는 긴 반복 문자열과 없는 phrase의 의도적 worst-case membership 검색이며 전체 앱 성능이 아니다. 짧은 고유 페이지는 median 약 0.013ms overhead, 긴 고유 페이지는 거의 동일하다.
