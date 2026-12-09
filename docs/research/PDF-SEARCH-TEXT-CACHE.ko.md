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
