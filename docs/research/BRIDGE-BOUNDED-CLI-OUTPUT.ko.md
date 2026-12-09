# 공통 셸 CLI 출력 경계
기준 main: 8c1df618aee53ad01af8330087ff28e29db6db86. 기존 bridge.output은 subprocess.run(capture_output=True)로 전체 stdout/stderr를 확보한 뒤 개별 호출자가 크기를 검사했다. 따라서 네트워크/오디오/세션/외장 저장소의 잘못된 응답이 공통 메모리 제한 없이 누적됐다. 새 구현은 stdout/stderr를 동시에 읽고 합산 8 MiB를 넘는 첫 바이트에서 실패한다. 기존 LC_ALL=C, UTF-8 replacement, universal newline, 종료 코드, 직접 자식 소유권 및 기본 timeout 유지. timeout은 파이프와 EOF 이후 대기에 공통 적용. 성공한 작업을 재실행하지 않는다. 프로세스 생성 자체와 커널 D-state 대기, 다른 후손의 종료, Python allocator 및 decoded string까지의 총 RSS 상한은 보장하지 않는다.

로컬 Linux 컨테이너에서 원본 output 함수와 변경 함수만 동일 imports로 추출해 실제 프로세스 테스트 실행: baseline overflow 3 subcases 실패, candidate 6 tests 통과. /usr/bin/head /dev/zero 256 KiB 15쌍, 32 MiB 3쌍 교대 측정(tracemalloc, Python 할당량 중앙값; RSS 아님). 256 KiB 정상: 2.899→2.766 ms, 0.771→0.524 MiB. 32 MiB: 64.829 ms/96.065 MiB 성공→7.139 ms/8.539 MiB 의도된 제한 실패. 후자는 동일한 성공 작업의 속도 비교가 아니다. 시간 값은 환경에 따라 변동. 추출된 함수 fixture 결과이며 실제 Wayland 서비스나 전체 테스트는 아님.

재현:
```sh
python3 -B tests/test_bridge_output_bounds.py
git show 8c1df618aee53ad01af8330087ff28e29db6db86:companion-shell/bridge.py > /tmp/mm-bridge-baseline.py
python3 -B tests/benchmark_bridge_output.py --baseline /tmp/mm-bridge-baseline.py --candidate companion-shell/bridge.py
```
기존 runtime-recovery CI에 회귀 테스트를 추가했다. 실제 장치의 다중 장치/큰 저장소 inventory 및 D-Bus 응답 크기, 전체 CI는 미검증. 기존 #1234의 capabilities 병렬화와 별도 변경이나 bridge.py 통합 시 재검사 필요.

## 후속: 회수 불능 자식의 종료 대기 및 admission 경계
Popen context manager를 제거했다. stdout/stderr 명시적 close, 직접 자식 kill 뒤 최대 200ms wait. 아직 종료되지 않은 자식은 process-local budget에 남기고, 다음 명령 입장 시 nonblocking poll로 회수한다. 동시 실행 및 미회수 합산 8개로 제한한다. launcher 자체가 exec 전 커널에서 멈추는 경우와 실제 D-state 해제, 여러 bridge 프로세스의 전역 자식 제한은 보장하지 않는다. 새 임시 fixture는 이전 후보에서 1/3 실패(무제한 wait), 새 후보 3/3 통과; 실제 Python 자식 출력·timeout·overflow 및 FD 확인, D-state 자체는 mock. 원본/후보 출력 처리 구간 checksum 3765efc8/62aa7c87. 앞선 측정은 이전 후보 기준이며 이 후속의 latency/peak 수치는 미측정.
