# 참조 보드 미리보기 및 가져오기 소유권

기준 `e60c94c1b8360dc230b7b76b3038a2bd58fc63e9`. _reload는 새 preview paths를 게시한 뒤 boardChanged를 동기 발행한다. 관찰자가 그 안에서 다른 보드를 선택하면 새로운 paths를 게시하고 기존 previews를 청소한다. 바깥 호출은 오래된 로컬 paths로 돌아와 새 미리보기를 삭제한다. 실제 임시 JPEG 이름과 파일 쓰기로 재현. 정리 기준을 현재 게시된 _preview_paths로 교체. 이미지 ID/digest URL 및 파일 경계 유지.

동일 import worker submission failure pattern은 실패한 pool을 취소·교체하여 다음 제출이 거부된 decode를 실행하지 않도록 한다. busy notification 전에 queued delivery 등록. _finish는 commit/reload/preview 정리까지 busy를 유지하고 중첩 completion을 차단하며 최종 알림 전에 해제한다. close가 중간에 발생하면 더 이상의 완료 알림 없음. 기존 보드 데이터/배치/라이선스 변경 없음. DB commit 성공 뒤 독립 reload 실패 처리 개선은 별도 범위.

검증: Python 3.13.5 실제 ThreadPoolExecutor, 임시 filesystem, _reload/_write_preview와 importBoardImages/_finish 원본 구간 UTF-16 FNV-1a f2347016/3ac9a0af, 후보 3084fcdb/33db3922. 실제 메서드 수행, store/Qt signal/QUrl 대역. 기존 0/4 (3 failures, 1 error), 수정 4/4. 실제 BoardStore/Pillow/Qt host 테스트 4개를 기존 test_board_qml.py에 추가. Qt runtime/full checkout 미확보, 실제 Qt CI 필요. 
