# Music library storage generation
기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 기존 MusicLibrary는 최초 private_path 이후 저장소 경로/권한 변경을 확인하지 않는다. Calendar/Tasks의 공통 PrivateStorageIdentity를 재사용해 transaction/commit 경계 및 rows, playlists, combined snapshot, source(artwork 포함) 앞뒤를 검증한다. 기존 read-only savepoint는 caller transaction 내부에서도 동일하게 동작. 관찰된 retirement는 영구 실패하며, commit 전에 확인하면 rollback한다. 원본 오디오의 fingerprint, SQLite schema/playlist conflict/metadata bounds 유지. 이미 재생 중인 곡의 취소나 same-UID sandbox, 관찰 사이의 모든 race 방어를 주장하지 않는다.
실제 CPython 3.13.5/SQLite 3.46.1, production MusicLibrary 전체 클래스 조각 FNV-1a abd41e43→70fea9a7 일치 확인. 실제 PrivateStorageIdentity, SQL metadata helpers, fingerprint 및 파일시스템 fixture 사용. 원본 RED 7 failures → GREEN 5/5. 네 read path/다섯 write path, 파일·부모 교체, 권한 복구, rollback, nested savepoint 및 정상 다중 연결. 실제 audio decode는 이번 테스트의 범위 밖. 전체 repo/Qt/CI 미실행. #1737의 inspect_track FD 수정과 다른 함수 및 변경 범위.
```sh
python -m unittest discover -s apps/native/tests -p test_music_storage_generation.py -v
```
