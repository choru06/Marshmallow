# ZIP 압축 해제 백엔드 (OS-13)

#521의 기존 파일 작업 identity, 분할 처리, 취소 및 배타적 rename을 재사용합니다. 아직 GUI와 ZIP 생성 및 TAR는 연결하지 않습니다.

## 호출 계약
`extract_zip(source, expected, destination, destination_id, name, cancel, progress=None)`는 선택된 일반 파일의 entry_identity, 대상 directory_identity, 절대 경로, 새 폴더 이름, 취소 Event를 받습니다. progress(done, total)은 실제로 기록한 바이트를 전달합니다. 100%는 공개 완료 후에만 표시합니다. 반환 True는 새 폴더 공개 및 동기화/정리 확인, False는 공개 성공 후 경고입니다. 예외(ValueError, OSError, zipfile.BadZipFile, Cancelled 및 기타 압축 파서 오류)는 자동 재시도하지 말고 안내합니다.

## 지원 및 한도
- 단일 디스크의 일반 ZIP, 저장/Deflate 방식, UTF-8 또는 ZIP 표준 CP437 파일명. 암호화, ZIP64 중앙 디렉터리, 분할 ZIP, TAR, 기타 압축 알고리즘은 미지원입니다.
- 입력 및 전체 해제 크기 각각 2GiB, 중앙 디렉터리 8MiB, 암묵적 상위 폴더 포함 최대 5,000개 항목, 경로 최대 32 구성 요소, 항목별 팽창 비율 1,000배 제한. 비정상적으로 압축률이 높은 정상 파일도 제한될 수 있습니다.
- 압축을 풀기 전 중앙 레코드의 실제 개수·크기를 확인합니다. 절대 경로, 상위 경로, 역슬래시, 콜론, 제어문자, 중복 및 Unicode 정규화/대소문자 충돌, 링크·특수 파일의 Unix 모드, 파일/폴더 충돌을 거절합니다.
- private staging에서 일반 파일(최대 0600)과 폴더(최대 0700)만 생성하고 실행 권한, 소유권, 시간, ACL, 링크 등 아카이브 메타데이터를 복원하지 않습니다. 파일을 분할 기록하고 CRC 검사를 통과한 뒤 전체 구조를 검증하고 동기화합니다.
- 완성 폴더는 Linux renameat2 RENAME_NOREPLACE로 새 이름에 공개합니다. 원본 ZIP 및 기존 대상은 삭제하거나 덮어쓰지 않습니다. 공개 전 취소/실패 시 기록된 staging inode만 제거하며 알 수 없는 항목은 지우지 않습니다.
- 원본/대상의 identity 재검증, NOFOLLOW 및 디렉터리 FD는 외부 동시 변경과 동일 UID 프로그램의 개입까지 막는 샌드박스가 아닙니다. 마지막 검사와 공개 사이 경합, 강제 종료 및 전원 장애, 블로킹 I/O 즉시 취소는 완전히 방지하지 못합니다. 정리 실패나 강제 종료 시 .mallow-unzip-*이 남을 수 있습니다. 사용자에게 자동 삭제/재시도하지 않습니다.

## 검증
`python3 -B -m unittest discover -s apps/native/tests -p test_files_zip.py -v`. 실제 임시 파일시스템에서 중첩/숨김/빈 폴더, 바이트 진행률, 경로/형식 위반, 위조 레코드 수, CRC 손상, 한도, 취소, 원본/대상 교체, 공개 충돌, 예상 밖 임시 항목과 공개 후 동기화 실패를 확인합니다.
