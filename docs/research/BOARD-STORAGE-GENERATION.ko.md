# Reference board storage generation
기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. BoardStore의 초기 private_path 이후 연결 retirement 검증 누락을 공통 PrivateStorageIdentity로 해결한다. transaction 전/commit 전후, direct boards/cards 전후 검증으로 이미지 preview cache snapshot 및 모든 mutation을 보호한다. add/arrange/restore_layout은 기존 transaction 경계에 의존한다. 기존 schema, preview size, data_version invalidation, edit revisions 유지. #1674의 SQLite 길이 제한과 별개의 변경. 관찰된 retirement만 영구 폐기하며 같은 UID sandbox/모든 race 방어를 의미하지 않는다. commit 이후 감지 시 이미 완료된 commit은 rollback할 수 없다. 기존 표시 UI cache 자체는 범위 밖.
실제 CPython 3.13.5/SQLite 3.46.1, 원본 production BoardStore ctor~card_snapshot FNV-1a f33aefb4→5857b710, edit/remove/rename e6728289, remove_board 78946951 로컬 일치. 실제 schema, PrivateStorageIdentity, geometry/identity/label 및 파일시스템 fixture. RED 7 failures → GREEN 5/5. 네 read (cached/uncached snapshot 포함), 다섯 mutation, 파일/부모 교체, 권한 복원, commit 전 rollback, 동시 연결/정상 preview cache invalidation. add/arrange 및 실제 이미지 decoding/Qt 전체 테스트는 미실행. 
```sh
python -m unittest discover -s apps/native/tests -p test_board_storage_generation.py -v
```
