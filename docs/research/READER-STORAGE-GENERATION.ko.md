# Reader storage generation consistency

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 기존 ReaderStore는 최초 private_path 확인 이후 파일/상위 폴더가 교체되거나 권한이 달라져도 기존 SQLite 연결의 결과를 반환한다. 이미 CalendarStore/TaskStore에서 사용하는 PrivateStorageIdentity를 재사용한다. 모든 public read에서 조회 전후 관찰, read snapshot/write transaction 전후 관찰 및 commit 전 검증/rollback을 수행한다. OPML import의 기존 transaction 안에서 feeds() 호출을 유지하기 위해 단일 SQL에는 별도 BEGIN 없이 _read_rows를 사용한다. 스키마와 읽기 순서, ID/flags는 그대로 유지한다. 같은 UID에 대한 보안 샌드박스가 아니며, 관찰 사이에 변경 후 복원되는 경쟁을 모두 차단한다고 주장하지 않는다. commit 이후 발견 시 이미 완료된 commit을 되돌릴 수 없다. UI의 기존 표시 캐시는 이번 범위 밖이다.

실제 CPython 3.13.5 / SQLite 3.46.1, 로컬 최소 모듈 환경. GitHub 원본 ReaderStore class 전체와 notes_store private_path/PrivateStorageIdentity/search_key 조각 FNV-1a 각각 85a1dea3/33b6864 일치 확인, candidate class a3b75e8c. 실제 SQLite DB, 파일 교체/상위 경로 교체/권한 복원, 7 read path의 SQL trace-time retirement, transaction rollback, 두 connection 및 nested read 검증. 원본 RED 11 failures → GREEN 6/6. 로컬 class 전체와 실제 helper 코드 검증, 전체 repo checkout/Qt/CI 미실행. 파일 stat 비용이 추가되는 안정성 수정이다.

```sh
python -m unittest discover -s apps/native/tests -p 'test_reader_storage_generation.py' -v
```

## OPML 최종 게시 경계
기존 host의 OPML export 동작을 export_subscriptions로 옮기고 publish_new_file의 before_publish callback에서 저장소 identity를 재검사한다. 스테이징 fsync 이후, 링크 이전에 관찰된 파일/폴더/권한 변경은 출력과 staging 모두 남기지 않고 실패한다. 기존 destination no-replace, sync-warning 계약 유지. CPython 실제 filesystem/fsync/link, 원본 host와 동등한 callback 없는 export RED 3 subtest failures → GREEN 2/2; 앞선 6개 포함 8/8 통과. notes_files 실제 publisher 조각 FNV-1a 45821136, 원본 reader_opml ae86e743, 후보 35e9987b. 전체 UI/CI 대기.
