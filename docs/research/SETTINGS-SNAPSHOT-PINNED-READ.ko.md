# 설정 스냅샷의 inode 선검증
기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. _read는 읽기용 open 후 type/owner/permissions/size를 확인하여 실제 FIFO 등 특수 파일을 먼저 열었다. O_PATH|O_NOFOLLOW로 먼저 pin, regular/uid/mode/size 확인 후 /proc/self/fd에서 동일 inode만 읽기용 reopen. 전후 stamp 및 이름 검사 유지. 추가 open/fstat 비용을 감수하여 장치 open side effect를 예방. 커널 I/O 자체의 hard deadline 또는 비협조적 pathname CAS를 보장하지 않음.

Linux CPython 3.13.5 전체 _read 추출본 FNV 원본 596ea6ca/후보 63916359. 4/4 로컬 테스트: FIFO/directory/symlink 일반 read open 시도 각각 1→0, 실제 rename 사이 pinned inode 확인 및 결과 거절, 정확 4MiB와 권한 정책, reopen 실패 시 FD 정리. 실제 장치 노드를 열지 않았으며 전체 CLI/CI 미실행. 기존 test_settings_snapshots.py에 신규 테스트 4개 추가.
