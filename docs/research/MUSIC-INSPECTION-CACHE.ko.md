# 음악 반복 가져오기: 검증된 메타데이터 관측 재사용

기준 8c1df618aee53ad01af8330087ff28e29db6db86. 동일 파일의 Mutagen 태그 및 Pillow 내장 이미지 추출을 반복하지 않도록 창별 단일 worker가 보관하는 LRU (256 entries / 20MiB accounting budget). key = file fingerprint(dev, inode, size, mtime, ctime) + filename (fallback title); stable original path와 임시 procfd path는 캐시 결과에 저장하지 않는다. 동일 fingerprint/name은 기존 파일 변경 감지 계약과 동일한 가정이며 content hash는 아님. cache hit도 lstat, pinned O_PATH, readable fd open, fstat/path 재검증 수행; DB commit 전후 전체 observation 재검증 그대로. 실패한 parsing/thumbnail 미보관, 반환 map 별개, 성공 제거/실패한 import/close에서 cache clear. 추가 메모리 상한은 accounting estimate이며 RSS 아님. 실제 장기 I/O 오류가 동일 fingerprint에서 일어나는 경우 내용 재해석 없이 readable FD 검사까지만 한다는 tradeoff.

실제 Linux CPython 3.13.5 / Mutagen 1.47 / Pillow 12.3.0, 64개 tagged WAV + 768×768 noise PNG art each, 5 alternating samples after warmup. Exact source block FNV baseline 394c06cc / candidate b31ab5ed. Final version:
- cold median 1005.127 → 1006.173 ms; warm 933.871 → 1.548 ms.
- cold raw before [1014.053458,966.333609,1005.885084,999.956122,1005.126562], after [1066.762346,1000.751591,1006.173283,1004.616863,1022.540336].
- warm raw before [958.724512,933.870698,913.080652,908.255734,1068.778466], after [1.514993,1.548262,1.530586,1.575173,1.832801].
- all row/metadata/JPEG bytes equal, parser denied on hit, procfd alias path, changed tags, bounded eviction checked. Local isolated source block only; new actual test module and benchmark provided; Qt/DB entire import and full CI pending. Not a 600x overall app claim. Previous SQL-only experiments rejected due mixed/changed regression; no SQL behavior altered.

## Wave 4B 통합 검증 (2026-12-09)

HEAD의 ctime 포함 fingerprint, O_PATH/readable fd 검증, 폴더 이름 필터, commit 전후 observation 재검증 및 FutureDelivery를 유지했다. #1326의 라이브러리·재생 목록 SAVEPOINT 읽기와 #1349의 SQLite 내부 64KiB artwork 제한/독립 I/O 실패 처리를 결합했다. ValueError를 포함한 가져오기 실패·제거·종료에서 캐시를 비운다. WSL CPython 3.12.3/Pillow 12.3.0/Qt 6.12.1에서 음악 회귀 29개 통과. 제공 benchmark의 캐시 미사용/사용 비교: cold median 556.180/576.751ms, warm 591.153/1.291ms. 실제 row/JPEG 값 동일. warm 수치는 캐시가 없는 실행과의 함수 비교이며 전체 앱이나 기존 HEAD 대비 성능 배수가 아니다.
