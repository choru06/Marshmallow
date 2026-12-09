# ZIP central directory bounded-buffer validation

Parent #1256 (a6c26ce27d0a9375eeaaef43e881c607a90d893f). Per-entry read/seek/tell in _central performs redundant Python and stream work before ZipFile independently parses the same directory. Read the already validated <=8 MiB directory once, then use offsets/struct.unpack_from. Reject short read, header/magic/count/length overflow, existing EOCD/ZIP64/single-disk limits unchanged. Check cancellation before bounded read, per entry and on completion. The temporary buffer is released before ZipFile allocates its own directory. Tradeoff: up to 8 MiB transient bytes vs baseline per-header buffer, more contiguous I/O in exchange for fewer stream calls; no change to payload extraction, publication, CRC, or ZipFile parsing.

Actual local CPython file-backed zipfile fixtures, 20 alternating runs after warmup; baseline/candidate exact _central FNV-1a a699d6e7 / 2d51ea6.
| fixture | baseline median ms | candidate median ms |
|---|---:|---:|
| 100 entries | 0.080 | 0.027 |
| 4900 entries | 3.854 | 1.061 |
| 4900 entries, 1000-byte member comments | 5.634 | 1.587 |

4900 entries stream method calls read/seek/tell 4902/4903/4901 → 3/3/0 (not syscall counts). 5000 randomized central/EOCD mutations had identical accept/reject/count. New unit checks actual ZIP, malformed headers, short read and cancel; full checkout/CI pending. This is central preflight only, not end-to-end archive extraction. Stacked on #1256 to preserve cancellation and normalization; retarget after parent merge.


## Wave 4B 통합 검증 (2026-12-09)

HEAD의 distinct-component cache, prefix 충돌 검사, CRC 검사 및 계획/검사/생성/해제의 취소 전파를 유지했다. 중앙 디렉터리 전체 버퍼만 새로 읽으며 stream 위치는 EOCD 시작에 남는다. 기존 per-header read 취소 fixture는 버퍼 read 시점으로 옮기고, 별도 취소 토큰 회귀로 entry 사이 체크도 유지했다. #1345의 게시 전 manifest, pinned root receipt, 게시 후 전체 트리/경로/부모 검증과 staging의 비재귀 정리를 결합했다. 게시 후 취소는 rollback으로 취급하지 않으며 외부 대체물은 삭제하지 않는다. WSL Linux/CPython 3.12.3에서 test_archive*.py 34개 통과. 4900-entry fixture는 read/seek 각각 3회이며, short read·header/count/length 손상·취소·외부 교체·sync 실패 회귀를 포함한다.
