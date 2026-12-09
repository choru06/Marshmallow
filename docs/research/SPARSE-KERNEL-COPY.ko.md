# Large sparse extent kernel transfer

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 기존 희소 파일은 SEEK_DATA/SEEK_HOLE로 빈 영역을 생략하지만 모든 data extent를 사용자 공간 read/write. 기존 8MiB kernel threshold, 1MiB chunk, 같은 filesystem 조건을 각 큰 extent에 적용. _copy_kernel 시작 논리 offset 추가; 부분 전송 후 unsupported/zero 시 정확한 현재 offset에서 일반 read/write로 복귀, 남은 extent에서는 kernel 재시도 없음. 작은/전체 hole 및 밀집 파일 기존 처리, source identity/취소/진행률/배타적 publish/fsync 계약 유지.

## 검증
Linux 실제 임시 FS, CPython 3.13.5, 논리 256MiB / data 64MiB (32MiB 두 extent), 6회 교차 + warmup. 정확한 생산 함수 블록 FNV-1a 85094407 / 9aa58d40. payload+file fsync 측정(파일 열기/닫기, staging/publication/directory sync 및 checksum 제외).
- 기준 ms: 63.891,48.241,43.625,42.548,53.469,64.217; median 50.855
- 후보 ms: 35.471,35.709,35.116,34.987,36.016,36.087; median 35.590 (30.0% 단축).
- 실제 payload calls read/write 64/64 → copy_file_range 64 (나머지 seek/fsync 등 별도); 모든 파일 SHA-256/size/sparse 및 progress 동일.
- 부분 전송 512KiB 후 EOPNOTSUPP injected: 시작 16MiB → 16.5MiB 정확한 오프셋, 이후 extent kernel 재시도 없음.
- 신규 full copy_file regression tests: 실제 kernel/fallback, partial+4 errno/zero, hard error/cancel/no publication. 기존 small sparse tests 유지. 전체 repository checkout 및 Qt unavailable, CI 미실행. 파일시스템/장치별 성능 다를 수 있고 전체 복사 latency 측정 아님.
