# 사용자 공간 파일 복사의 재사용 버퍼
기준 main 8c1df618aee53ad01af8330087ff28e29db6db86. 대용량 파일의 kernel copy가 불가능하거나 희소 extent가 사용자 공간 경로를 사용하는 경우, 기존 _copy_range는 매 1MiB마다 bytes를 할당하고 다음 읽기 중 이전 bytes도 보존한다. 멀티 chunk에만 1MiB bytearray/memoryview를 한 번 할당하고 Linux readv로 재사용한다. 단일 chunk/빈 영역, partial read/write, cancellation, progress, offset, EOF 및 publication 계약은 유지. 커널 fast path, fsync, staging은 변경하지 않음. #1348은 희소 extent의 kernel fast path이며 fallback은 별도.

Linux 실제 임시 파일, 정확한 _copy_range 추출본(FNV-1a f0e6526c/86d32865), 신규 회귀 5개: baseline 1 실패(재사용 buffer 없음), candidate 5/5 통과. 부분 read 17777B, write 12345B, nonzero offset, cancellation, EOF, zero-write, small/empty 경로 확인.
32MiB 실제 파일 payload transfer, 12쌍 교대+warmup, 동일 SHA-256:
- p50 9.870→9.767ms, tracemalloc Python peak 2.002→1.002MiB (약 50% 감소).
- 파일 열기/닫기, fsync, checksum, publication 및 physical device I/O 지연 제외. throughput 유의미 향상 주장 없음. RSS 아님. 새 benchmark는 각 worktree를 별도 프로세스로 실행하므로 환경에 따른 수치 차이 가능.
전체 repo/Qt CI 및 물리 파일시스템 간 전송 미검증. Linux 대상 readv 사용.

```sh
python3 -B -m unittest apps.native.tests.test_files_copy_buffer
python3 -B apps/native/tests/benchmark_files_copy_buffer.py --baseline /path/to/base --candidate /path/to/candidate
```
