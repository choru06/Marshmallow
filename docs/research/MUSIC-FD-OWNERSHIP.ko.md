# Music inspection descriptor ownership
기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. os.open 후 fdopen wrapper 생성이 실패하면 wrapper가 FD 소유권을 갖기 전에 예외가 발생한다. pinned FD만 finally에서 닫던 기존 inspect_track는 별도 read FD를 누출하고, inspect_batch는 오류를 건너뛰므로 반복 실패가 누적된다. os.fdopen(closefd=False) + explicit finally os.close(fd)로 소유권을 한 곳에 유지. 정상 metadata/identity/cache/artwork 및 skip 계약 유지. 외부 코드/의존성 추가 없음.
실제 CPython 3.13.5, Mutagen 1.47.0, Linux /proc/self/fd 및 실제 WAV. GitHub inspect_track 원본/후보 FNV-1a 756c820e/a95f2a3d (trailing whitespace를 제외한 로컬 원본 각 행 hash 일치). 실제 inspect_track 및 inspect_batch 조각, fingerprint/safe_text 재현; 빈 cover의 thumbnail helper만 대역. wrapper construction 실패 직접/32회 batch 누적 RED 2 failures → GREEN 3/3, parser exception/정상 WAV도 FD 폐기 및 metadata 확인. 로컬 최소 모듈, 전체 CI/Qt/cover rendering 미실행.
```sh
python -m unittest discover -s apps/native/tests -p test_music_fd_ownership.py -v
```
