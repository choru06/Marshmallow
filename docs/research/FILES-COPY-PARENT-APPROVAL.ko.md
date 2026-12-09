# 파일 복사의 원본 부모 승인 경계

기준 a71d92b0f9588771014f91f1316386182dcb86b1. 일반 paste 단일 및 batch copy는 CopyPlan.parent_id를 전달하지 않았으나 move/split copy는 전달했다. 이미 만들어진 두 디렉터리의 동일 inode hardlink를 사용해 부모 경로를 교체해도 file_identity가 그대로 유지되는 경우를 재현. 기존 copy_file의 source_directory 검증을 일반 단일 및 모든 batch item에 전달. batch optional keyword는 기존 비 GUI 호출을 유지하고, 제공 시 동일 부모 경로와 3-field tuple을 검증한다. 기존 collision/cancellation/partial receipt 및 no-replace 계약 유지. folder copy 및 같은 UID 비협조적 rename의 원자적 CAS 보장은 범위 밖.

로컬 CPython 3.13.5 실제 임시 디렉터리 및 hardlink/fsync/link publication: 기존 무바인딩 경로가 교체 후 complete를 반환하는 재현, 후보의 사전/복사 중/파일 사이 부모 교체 거절 및 정상/잘못된 identity 총 5 tests 통과. copy_file 전체 함수 FNV e2f2bd1e, 후보 copy_batch 전체 520c6a1e 일치. 소형 dense copy fixture 사용(전체 checkout 및 Qt host 실행 아님). 기존 test_files*.py discovery. 신규 단일 engine regression 포함. 실제 host dispatch는 diff 확인, CI 대기.
