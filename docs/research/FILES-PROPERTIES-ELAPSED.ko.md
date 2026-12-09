# 파일 속성 조회의 elapsed publication 경계
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 폴더 속성 집계는 CLOCK_MONOTONIC을 사용해 suspend를 제외하고, 마지막 directory identity re-pin/fstat 이후에는 시간 제한을 재확인하지 않았다. BOOTTIME 기반으로 변경하고 final identity 검증 이후 deadline을 재확인한다. 만료되어도 교체된 root는 반드시 거절하며 일반 파일 속성, 취소, partial 정책, no-follow 및 FD lifetime 유지. 실제 kernel I/O 중단이나 atomic snapshot 보장은 아니다.

Linux CPython 3.13.5: 원본/후보 전체 독립 모듈 FNV-1a UTF-16 4f0584b1/6d12631a. 실제 임시 폴더·파일과 모의 clock으로 신규 4 tests: 기준 2 실패(절전 모의, final re-pin), 후보 4/4 통과. root replacement rejection 및 정상 결과/FD 수 유지. 실제 절전/Qt/전체 CI 미검증. 기존 monotonic fixture를 새 clock seam으로 이동(기존 테스트 삭제 없음). CI existing test_files*.py discovery.
```sh
python3 -B -m unittest apps.native.tests.test_files_properties apps.native.tests.test_files_properties_elapsed
```

추가 로컬 회귀: 기존 test_files_properties.py의 clock 관련 5 및 exact nested limit, unreadable, cancellation, FD cleanup 4 tests를 추출하여 새 clock seam으로 실행. 9/9 통과. 신규 4와 합계 13 tests; 전체 원본 suite/CI는 미실행.
