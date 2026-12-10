# 사진 앱 작업 제출과 완료 소유권 — 2026-12-10

기준 `e60c94c1b8360dc230b7b76b3038a2bd58fc63e9`. [PDF의 별도 작업](https://github.com/choru06/Marshmallow/pull/1879)과 같은 ThreadPoolExecutor.submit의 enqueue-before-thread-start 계약이 PhotosHost에도 존재한다. Python 3.13 실제 Thread.start를 RuntimeError로 실패시키고 다음 요청을 허용하자 기존에 거부한 파일 쓰기가 실행되는 것을 재현했다. 신규 패키지/외부 코드 이식 없음. 실패한 one-worker pool을 cancel_futures=True로 폐기하고 새 pool 생성; 자동 재시도하지 않는다.

FutureDelivery.watch를 busy 알림 이전에 등록한다. 실제 delivery는 queued connection이므로 이미 완료된 future도 동기 재진입하지 않는다. callback이 preview/selection/photosChanged를 발행하는 동안 기존 future로 busy를 유지하고 callback 소유권만 소비하여 이중 완료를 막는다. 최종 changed 이전에 busy 해제; 이때 관찰자는 다음 요청을 시작할 수 있다. close는 idempotent하며 후속 제출/완료를 차단한다. 저장 실패 후 dirty/편집 상태 유지, 기존 에러 문구 및 예상 밖 예외 전파 유지. 의도된 내부 계약 변경: 중간 결과 알림에서는 busy=true; commit 완료 알림에서만 새 작업 가능.

검증: Python 3.13.5 실제 ThreadPoolExecutor, Thread.start 실패, tempfile, 실제 _start/_finish source slices (기준 UTF-16 FNV-1a 79736668, 996 chars, 후보 01368c23, 1847 chars), 실제 wait_for_photos 메서드; Qt signals/delivery와 호스트만 대역. 기존 1/4 (2 failures, 1 error) → 후보 4/4. 별도 baseline 실험에서 거부된 파일이 다음 요청 후 존재함을 확인. test_photos_qt.py에 실제 host.saveCopy/dirty, close/reentry/exception 네 개 회귀 추가. PySide6/전체 checkout 미확보로 실제 Qt 테스트 미실행; CI에서 필수. Qt 경고/전체 UI/실기기 검증을 통과했다고 주장하지 않는다.
