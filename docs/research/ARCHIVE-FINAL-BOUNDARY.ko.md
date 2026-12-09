# ZIP 압축 해제 최종 승인 경계
기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. build 내부 _source 종료 후 staged manifest scan 동안 ZIP 원본이 교체될 수 있고, 마지막 check_cancel이 대상 경로 검증 뒤에 있었다. 최종 check_cancel 후 원본 regular inode/metadata 재검증, 이어 destination/stage/staged root 검증 뒤 RENAME_NOREPLACE 수행. 기존 post-publication receipt, cancellation 및 mtime 복원 유지. 원본에 대한 원자적 CAS나 비협조적 동시 mutation 방지는 아니다.

Linux CPython 3.13.5, 원본/후보 _publish 전체 함수 FNV-1a d1dba037/57698ed4. 실제 _source, archive_fs._plan/renameat2와 ZIP reader fixture build를 이용한 4개 비교 테스트(8회 실제 실행) 통과: source 교체 기존 True+게시→후보 ValueError+미게시, destination 교체 기존 False+retired 게시→후보 ValueError+미게시. 정상/취소/FD 수 및 staging cleanup 유지. 실제 전체 extract_zip 신규 회귀 4 tests를 기존 CI에 추가했으나 로컬은 _publish/_source 추출본 및 ZIP fixture build를 사용했다. 전체 checkout/Qt/CI 미검증.

재현: python3 -B -m unittest apps.native.tests.test_archive_final_boundary
