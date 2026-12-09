# 파일 스캔의 공유 metadata hint 판정
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 일반 파일에서 preview/open/compat 각각 suffix를 계산하고 open/compat는 같은 경로 안전 검사 반복. 한 번 suffix, non-file 빠른 종료, 열기/호환 후보가 있는 경우에만 공통 안전 경로 검사 1회. preview의 기존 정책(unsafe name이라도 preview metadata 가능) 및 4096 compat path 제한 보존. 공개 검증 API는 별도 호출과 자체 suffix/path/mode 검사 유지; hint를 실행 승인으로 사용하지 않는다. 각 suffix 정책 helper 공유, 새 배포 모듈 없음. scan consistency fixture의 injection seam은 새 _scan_hints로 이동(기존 케이스 삭제 없음).

Linux CPython 3.13.5에서 실제 함수 추출본 + 실제 suffix 집합, 1170개 name/mode/path 조합 동일, RED 1 failure(3 suffix calls), GREEN 2/2(1 suffix call). 원본/후보 함수 FNV-1a UTF-16: preview cc57d5c0/5b67c54a, open 6e6582d0/c1ca1672, compat e43fdd8b/50918093, scan helper e6221491.
5000행 60쌍 교대 A/B, p50/p95 ms: asset 9.100/10.578→4.197/4.379, mixed 9.389/12.388→4.514/5.652. 함수 분류 단계의 합성 데이터 측정이며 stat/전체 scan/Qt 지연의 개선율은 아님. 재현 benchmark는 새 공개 validators를 baseline으로 사용해 독립 판정을 비교(원본 추출 benchmark의 baseline과 소량 wrapper 차이 가능). 전체 CI 미검증. 기존 test_files*.py discovery.
```sh
python3 -B -m unittest apps.native.tests.test_files_scan_hints apps.native.tests.test_files_scan_consistency
python3 -B -m apps.native.tests.benchmark_files_scan_hints
```

추가 실제 디렉터리 관측: _scan_once 전체 함수 원본/후보 FNV f68b636b/f9ad94b6, 실제 scan_directory, open_directory, identity/name key 함수 추출본. 5000항목(regular, dir, symlink, FIFO), 전체 snapshot 결과 동등. 최초 21쌍 p50/p95 ms: assets 53.358/74.183→51.747/88.451, mixed 47.484/54.104→42.872/80.769. GC를 매 측정 전 실행하고 결과 해제를 타이밍 밖에서 수행한 별도 41쌍: assets 43.697/67.107→39.187/78.335, mixed 41.432/44.164→36.719/38.687. p95 개선을 일반화하지 않는다(assets tail 악화, mixed 결과 변동). warm synthetic filesystem이며 실기/Qt 측정 아님. 기존 scan consistency 5 tests 모두 로컬 통과, 실제 디렉터리 판정 및 identity 신규 fixture 추가. 전체 CI 대기. 재현 benchmark의 --baseline old files.py는 현재 공개 validator를 참조하므로 추출 기준과 wrapper 차이가 있을 수 있다.
```sh
git show a71d92b0f9588771014f91f1316386182dcb86b1:apps/native/files.py >/tmp/mm-files-base.py
python3 -B -m apps.native.tests.benchmark_files_scan_hints --baseline /tmp/mm-files-base.py
```

## Wave 5B 통합 검증 (2026-12-09)
단어·문구 검색과 BrowserTab의 안전한 증분 필터링을 함께 통합했다. Qt 6.12.1 환경의 test_files*.py 486개가 건너뜀 없이 통과했다. 실제 독립 후보 판정·파일 identity·스캔 중 교체 회귀 검사를 포함한다. 현재 공개 판정 함수를 baseline으로 한 5,000행 분류 benchmark p50/p95 ms는 assets 14.266/19.909→5.094/8.087, mixed 15.786/20.228→6.215/9.529였다. 분류 단계만의 관측이며 전체 파일시스템·Qt 프레임 성능으로 일반화하지 않는다.

Qt 의존 Files 검사 프로세스가 정상 종료한 뒤 `gc: 57 uncollectable objects at shutdown` ResourceWarning 1건도 관측했다. 486개 테스트의 실패/건너뜀은 없었으며, QML 경고와 구분한다.
