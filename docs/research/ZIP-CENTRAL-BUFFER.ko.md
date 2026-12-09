# ZIP central directory bounded-buffer validation

Parent #1256 (a6c26ce27d0a9375eeaaef43e881c607a90d893f). Per-entry read/seek/tell in _central performs redundant Python and stream work before ZipFile independently parses the same directory. Read the already validated <=8 MiB directory once, then use offsets/struct.unpack_from. Reject short read, header/magic/count/length overflow, existing EOCD/ZIP64/single-disk limits unchanged. Check cancellation before bounded read, per entry and on completion. The temporary buffer is released before ZipFile allocates its own directory. Tradeoff: up to 8 MiB transient bytes vs baseline per-header buffer, more contiguous I/O in exchange for fewer stream calls; no change to payload extraction, publication, CRC, or ZipFile parsing.

Actual local CPython file-backed zipfile fixtures, 20 alternating runs after warmup; baseline/candidate exact _central FNV-1a a699d6e7 / 2d51ea6.
| fixture | baseline median ms | candidate median ms |
|---|---:|---:|
| 100 entries | 0.080 | 0.027 |
| 4900 entries | 3.854 | 1.061 |
| 4900 entries, 1000-byte member comments | 5.634 | 1.587 |

4900 entries stream method calls read/seek/tell 4902/4903/4901 → 3/3/0 (not syscall counts). 5000 randomized central/EOCD mutations had identical accept/reject/count. New unit checks actual ZIP, malformed headers, short read and cancel; full checkout/CI pending. This is central preflight only, not end-to-end archive extraction. Stacked on #1256 to preserve cancellation and normalization; retarget after parent merge.
