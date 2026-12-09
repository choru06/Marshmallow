# 폴더 복사 최종 취소 경계
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 최종 staged manifest 및 path 검증 뒤 마지막 check_cancel이 실행되어 그 사이 source/destination path가 교체되면 이전 검증에 의존하여 rename할 수 있었다. 마지막 협력적 취소 확인을 최종 path identity 검사 앞으로 이동. 추가 filesystem syscall 없이 source, destination, staging parent, staging root를 재확인 후 기존 RENAME_NOREPLACE. post-publication manifest/receipt 및 cancellation semantics 유지. 전체 tree에 대한 원자적 CAS나 동시 비협조적 rename 방지는 보장하지 않는다.

CPython 3.13.5 Linux: 실제 mkdir/renameat2/link/fsync, 전체 copy_folder 함수 FNV 원본 86307042/후보 390965c6. 최종 cancellation callback에 source 교체를 주입하면 원본 success+게시, 후보 ValueError+미게시; destination 교체 원본 ValueError이지만 retired 대상에 게시, 후보 양쪽 미게시. 정상 및 취소 포함 4/4 비교 테스트 통과. copy_file 전체 함수와 소형 dense copy fixture 사용. Qt 및 전체 CI 미검증. 기존 test_files*.py discovery.
