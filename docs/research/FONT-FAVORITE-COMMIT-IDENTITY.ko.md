# 글꼴 즐겨찾기 COMMIT 직후 저장소 세대 검증

기준 `e60c94c1b8360dc230b7b76b3038a2bd58fc63e9`. 기존 `Favorites`는 COMMIT 직전에만 storage identity를 검사한다. COMMIT 직후 같은 경로가 다른 파일로 교체되면 성공한 set/constructor가 더 이상 사용자가 승인한 저장소와 일치하지 않는다. 실제 SQLite COMMIT 호출 뒤 파일 rename 및 새로운 정상 SQLite 파일을 생성하는 deterministic fixture로 재현했다. 기존 파일에서 이미 완료된 쓰기를 롤백했다고 주장하지 않는다. 교체 파일에는 쓰지 않고 기존 연결을 영구 퇴역시킨다.

세 가지 COMMIT 경계(기존 schema read, 초기화 read/write, set) 모두 기존 `_check_storage`를 COMMIT 직후 호출. 신규 외부 코드·의존성·스키마 없음. 기존 MIT/GPL 경계 유지. 완전한 same-UID 공격 방지나 syscall atomicity를 주장하지 않으며 관찰 가능한 경합만 검출한다.

## 검증
Python 3.13.5, SQLite 3.46.1, Linux 실제 파일/DB. 기준 source/test Git blob을 로컬에서 일치 확인(`67c241419e6854e21d253017f6b8ae4fd2bee5dd`, `6bb2cbe88f201c7adb8aeb108f7a4ce2c58f98ac`), 의존 private_path/NotesError만 실제 소스에서 추출. 전체 test_font_catalog.py에 3개 테스트 추가. `python -B -W error::ResourceWarning -m unittest apps.native.tests.test_font_catalog`: 기준 17/19 test methods (3 subcase failures), 후보 19/19, 0 failures (0.286s). 기존 동시 초기화, writer lock, UTF-8 한도, DB/상위 폴더 교체 및 권한 검사 모두 유지. 실제 후보 blob `f8dbf6ff3fbe8ff8b2f5ac6f31c412bbdb656735`, 테스트 blob `40028c843fa4340283a4aa4262a71a61a5b3a2fd`. Qt/전체 저장소 테스트는 미실행. Draft.
