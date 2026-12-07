# 다중 파일 복사 백엔드

#521의 기존 파일 복사 엔진과 동일한 identity 계약을 사용하는 후속 구현입니다. 다중 선택 UI(#505) 및 파일 작업 통합 이후 호스트와 연결할 예정이며 현재 GUI에서 다중 복사를 실행할 수 있다고 주장하지 않습니다.

- 선택 시점의 절대 파일 경로와 file_identity를 BatchItem으로 고정하고, 대상 폴더와 directory_identity를 copy_batch에 전달합니다.
- 일반 파일 1~100개만 처리합니다. 빈 선택·초과·중복 대상 이름·잘못된 경로/identity는 쓰기 시작 전에 거절합니다. 폴더 재귀 복사, 링크 및 특수 파일 복사는 미지원입니다.
- 기존 copy_file을 순차 호출하여 원본 검증, 취소, 임시 저장, 배타적 공개, 원본/기존 대상 보존 계약을 재사용합니다.
- 진행률 콜백은 누적 쓰기 바이트와 전체 스냅샷 크기를 전달합니다. 전체 완료는 바이트 수가 아니라 BatchResult.status로 판정해야 합니다. 빈 파일도 실제 공개가 끝나야 완료이며, UI는 공개 전 100% 표시를 피해야 합니다.
- complete는 모든 항목 공개, cancelled는 취소, collision은 이름 충돌, check-required는 실행 중 상태 확인이 필요한 오류, cleanup-warning은 파일 공개 후 임시 데이터 정리 경고입니다. completed, stopped, unattempted로 작업 결과를 구분합니다.
- 첫 오류 또는 정리 경고에서 중단합니다. 이미 공개한 복사본을 자동 삭제하거나 실패한 항목을 자동 재시도하지 않습니다. 전체 일괄 원자성이나 자동 롤백은 제공하지 않습니다.
- 메타데이터 복사, 외부 경합, 하드 링크 지원, 강제 종료 및 블로킹 I/O 취소 제약은 기존 단일 파일 복사와 동일합니다.

검증: `python3 -B -m unittest discover -s apps/native/tests -p test_files_batch_copy.py -v`
