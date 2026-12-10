# 프로세스 갱신 시작 실패와 관측 소유권

- 기준: main `e60c94c1b8360dc230b7b76b3038a2bd58fc63e9`.
- 원인: Python ThreadPoolExecutor.submit은 큐에 작업을 넣은 뒤 스레드를 시작한다. 시작 실패 시 예외가 UI 슬롯으로 유출되고, 이전 관측의 PID/토큰이 유지되며, 이후 제출에서 거절된 작업이 실행될 수 있다.
- 실패한 executor의 미실행 작업을 취소하고 폐기한다. 기본 CPU/IO 샘플러의 기준점을 초기화하며 기존 worker-side 실패 경로로 빈 snapshot, 실패 상태, history gap 및 새 generation을 함께 공개한다. 사용자 정의 reader는 교체하지 않는다.
- 완료 전달 등록은 busyChanged 이전에 완료한다. GPU 요청은 실제 제출 성공 여부를 반환한다. 새 동작은 기존 프로세스 종료 권한을 확대하지 않는다.
- 중복 조사: #1850은 보조 GPU worker 시작 실패, 이 변경은 ProcessHost의 최상위 관측 lane.
- 외부 코드 도입 및 의존성 변경 없음. MIT 셸만 변경.
- 검증: Python 3.13 실제 ThreadPoolExecutor와 Thread.start 실패 주입. 원본 메서드 구간 FNV-1a 0xb09d08fb (2312 UTF-16 code units), 수정 0xc7692a5c (3288). 로컬 구간 harness에서 실제 실행기, 신호/전달 및 샘플러 대역 사용. RED 2 errors/1 failure/1 pass, GREEN 4/4 pass. 실패 generation 폐기, 재시도 큐, 기준점 초기화, busy 등록 순서 및 일반 reader 실패 보존 확인.
- 실제 ProcessHost/Qt regression 4개 추가, native-apps.yml 등록. 로컬 PySide6 미설치 및 GitHub DNS 제한 때문에 전체 Qt/CI 미실행. Draft로 검토 요청.
