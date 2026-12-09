# Font favorites storage observation and row allocation
기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 Favorites는 row count만 제한해 비정상적으로 큰 SQLite TEXT를 Python으로 물질화한 뒤 거절했고, 열린 SQLite 연결의 경로가 교체되어도 이전 DB 읽기를 계속할 수 있었다. SQLite SQLITE_LIMIT_LENGTH 2048 bytes(256 Unicode codepoints×4 + header margin), DataError를 invalid-favorites로 변환. DB 및 부모 inode/type/uid/private mode/link count를 연결/읽기/쓰기 전후 및 commit 직전 검증. 교체가 관측된 연결은 영구 invalid. 기존 schema/migration 없이 동시 읽기/초기화 및 writer rollback 유지. 같은 UID의 비협조적 pathname race에 대한 원자적 보장은 아니다.

Linux CPython 3.13.5 실제 SQLite와 private_path 추출본: Favorites 전체 클래스 FNV 91c49c47/eb086b77. 16MiB invalid TEXT SELECT의 Python tracemalloc peak 16,779,585→1,983 bytes (SQLite native allocation/RSS 측정 아님). 기존 retired DB가 old 값을 계속 반환함 재현, 후보는 경로/부모/권한 교체 및 복귀 후 거절. 로컬 6/6 tests(기준 재현 포함), 최대 4-byte UTF8 이름 256개, 동시 초기화 및 reserved writer read 성공. 기존 test_font_catalog.py에 신규 회귀 5개 포함. 전체 checkout/Qt/CI 미검증.

재현: python3 -B -m unittest apps.native.tests.test_font_catalog
