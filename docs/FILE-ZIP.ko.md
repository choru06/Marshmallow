# 파일 관리자 ZIP 생성 및 해제 백엔드 (OS-13)

#544 폴더 조사 및 #521 전송의 신원 검사, 취소, 배타적 rename을 재사용합니다. 아직 파일 관리자 UI에 연결하지 않습니다. 외부 프로그램을 실행하지 않고 Python 표준 zipfile을 사용합니다.

## 호출 계약

- `create_zip(source, expected, destination, destination_id, name, cancel, progress=None, *, compression=zipfile.ZIP_DEFLATED)`: 일반 파일 또는 폴더 하나를 대상 폴더의 새 .zip 파일로 묶습니다. 원본 루트 이름을 포함합니다. 생성 방식은 Deflate(기본) 또는 Stored입니다.
- `extract_zip(source, expected, destination, destination_id, name, cancel, progress=None)`: 일반 ZIP 파일을 새 폴더 하나에 해제합니다. 기존 폴더에 병합하지 않습니다.
- expected는 목록의 entry_identity, destination_id는 directory_identity, cancel은 Event입니다. progress(done,total)은 압축 전/해제 후 논리적 바이트 기준이며 완료 공개 전에는 100% 성공으로 표시하지 않습니다.
- True는 공개 및 동기화/정리 확인, False는 공개 후 동기화 또는 정리 미확인입니다. 예외는 자동 재시도하지 않습니다.

## 범위 및 안전성

- 일반 ZIP의 Stored/Deflate를 지원합니다. ZIP64, 분할, 암호화, TAR, 기타 압축 방식은 미지원입니다.
- 최대 5,000개 항목(암시적 폴더 포함), 논리적 2GiB, ZIP 입력/출력 3GiB, 중앙 디렉터리 8MiB. ZIP64 미지원에 따른 Python zipfile의 더 작은 파일/오프셋 한계도 적용합니다. 경로 구성요소 255 UTF-8 바이트, 전체 상대 경로 4,096바이트, 깊이 제한을 적용합니다. 원본 폴더 조사에는 #544의 별도 깊이 제한도 적용합니다.
- ZIP 중앙 디렉터리 길이/개수 및 실제 레코드 수를 사전 확인합니다. 절대 경로, 상위 경로 이동, 빈 구성요소, 제어문자, 역슬래시, 콜론, 심볼릭 링크와 특수 파일 속성, 중복/파일-폴더 및 NFC 대소문자 충돌을 거절합니다. 선언된 크기를 제한하고 스트리밍하며 zipfile의 CRC 확인을 사용합니다. 내용 자체의 악성 여부를 검사하는 도구는 아닙니다.
- 파일 최대 0600, 폴더 최대 0700 권한으로 생성하고 아카이브의 권한/소유자/시간/ACL/xattr는 복원하지 않습니다. ZIP 생성도 고정된 안전 권한과 기본 ZIP 시각을 사용합니다.
- 대상 내부 개인 임시 디렉터리에서 완성한 뒤 배타적 rename으로 공개합니다. 원본과 기존 대상은 덮어쓰거나 삭제하지 않습니다. 취소와 실패는 개인 임시 디렉터리를 정리합니다. 강제 종료 시 임시 데이터가 남을 수 있습니다.
- 외부 동시 수정, 동일 UID 프로그램의 staging 개입(임시 디렉터리 안에 넣은 데이터가 정리될 수 있음), 마지막 신원 확인과 rename 사이 경합, 전원 장애를 완전히 방지하는 샌드박스/트랜잭션은 아닙니다. 안정된 원본 및 신뢰할 수 있는 대상 디렉터리를 전제로 합니다. I/O 자체의 즉시 취소 및 압축 해제 시간 상한은 보장하지 않습니다. Linux renameat2 및 /proc/self/fd가 필요합니다.

## 검증

`python3 -B -m unittest discover -s apps/native/tests -p test_files_zip.py -v`로 한글 프로젝트 왕복, 일반 파일, 숨김/빈 폴더, 이름 충돌, 링크/경로 탈출, 용량 제한, 취소, 변경/교체 감지, CRC 손상, 위조 개수, 동기화 실패를 확인합니다.

독립 압축 관리자 `python -m apps.native archive`가 이 계약을 재사용합니다. 목록 조회는 동일 중앙 디렉터리/경로 검증을 적용하나 실제 파일 데이터나 CRC를 확인하지 않습니다. 출력은 새 파일/폴더 이름과 대상 폴더를 명시적으로 확인하여 작업합니다.
