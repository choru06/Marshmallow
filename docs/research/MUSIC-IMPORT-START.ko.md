# 음악 가져오기 작업 제출 경계

- 기준: main `e60c94c1b8360dc230b7b76b3038a2bd58fc63e9`. #1880은 저장된 재생 경로 검증이며 여기서는 worker submission만 변경한다.
- 원인: ThreadPoolExecutor.submit은 thread 시작 이전에 work item을 큐에 넣는다. 실패한 요청의 파일/폴더 검사가 이후 요청에서 수행될 수 있으며 import limit와 완료 등록 순서도 서로 분리되어 있다.
- 두 슬롯의 검증은 그대로 유지하고 공통 _start_import를 사용한다. OSError/RuntimeError 제출 실패에서 미실행 큐 취소, executor 교체 및 재시도 메시지. 성공한 제출에서만 limit/future를 공개하고 queued completion을 먼저 등록한다.
- 성공한 가져오기, committed/readback 분리, 캐시 정책 및 기존 수량 제한 유지. 신규 의존성/외부 코드 없음.
- Python 3.13 실제 executor + Thread.start 실패 주입, QUrl/저장소/검사 함수/신호 대역. 원본 methods FNV-1a a449eb48 (2379 chars), 변경 efaa6727 (2817 chars) GitHub source와 대조. RED 2 errors/1 failure/1 pass; GREEN 4/4 pass.
- 기존 test_music_host_refresh.py에 실제 host methods/QUrl 및 executor로 회귀 4개 추가. 기존 native-apps.yml test_music*.py에 포함. PySide6 미설치로 해당 통합 테스트와 전체 CI는 로컬 미실행. Draft 유지.
