# Mallow Compat — 명시적 프로세스 집합 메모리 계측

기존 native process manager RSS/CPU stat parser를 재사용하고 /proc/PID/smaps_rollup의 PSS를 추가한다. #513의 cgroup/PSI, #522의 기기 전체 에너지 계측과 독립적인 읽기 전용 모듈.

    python3 -B -m apps.compat.measurement snapshot --pid 1234 --pid 5678
    python3 -B -m apps.compat.measurement measure --pid 1234 --pid 5678 --duration 60 --interval 5

PID는 사용자 또는 향후 검증된 supervisor가 지정한다. 자동 프로세스 검색, 이름/창 제목을 통한 Wine/Android 귀속, 자식 추적, cgroup 생성/쓰기, kill/freeze, 데몬 없음. 한 번에 최대 16개 PID, 측정 2~600초, 간격 1~60초, 총 최대 120개 샘플. 일반 사용자만 실행. 측정 중에는 명시적으로 foreground에서만 대기하며 늦은 경우 샘플을 몰아서 실행하지 않는다.

## 데이터 의미

- RSS는 각 프로세스의 resident mapping 합계로 공유 페이지가 중복될 수 있다. PSS는 공유 페이지의 비례 몫이므로 지정 집합의 비교에 더 적합하지만 cgroup memory.current와 같은 값이 아니며 합산하지 않는다.
- Private_Clean + Private_Dirty는 해당 rollup 필드 합계만 의미한다. HugeTLB/GPU VRAM/커널 메모리 등 전체 소비량이 아니다. SwapPss는 별도 출력하고 없으면 null이며 RAM과 합산하지 않는다.
- 총합은 모든 PID의 read 및 identity 검증이 성공한 경우만 표시. 일부 실패 시 aggregate=null, 성공한 PID의 관측치는 개별 표시. 샘플은 순차 읽기이며 원자적 snapshot이 아니다.
- 측정 결과는 표본 중 최대 PSS 합계, 첫/마지막 CPU tick 차이를 SC_CLK_TCK로 환산한 CPU seconds. 샘플 사이 실제 최고값이나 종료한/새로운 프로세스의 CPU를 포착하지 못한다. CPU seconds는 여러 코어의 누적 시간이므로 경과 시간보다 클 수 있다. 전체 앱 피크, 앱 수명, 소비전력 및 작업 완료 증거가 아니다.
- PID directory fd를 측정 동안 유지. 동일 UID 네 가지와 Tgid(스레드 중복 제외), 시작 tick, directory device/inode를 재확인. 죽은 proc fd가 새 PID로 재사용되지 않음. exec로 동일 프로세스의 작업이 바뀌거나 같은 uid의 외부 작업을 자동 구분하지 않는다. 다른 프로세스와 공유하는 mm 등 특수 경우에도 앱 귀속을 주장하지 않는다.
- 모든 샘플이 완전해야 peak/cpu delta 표시. 종료/권한 변경/카운터 역행/일정 초과는 중단하며 부분 피크를 정상값으로 표시하지 않는다. 측정 구간 monotonic 기준이며 suspend를 완전히 검출하지 않는다. smaps_rollup은 커널 페이지 테이블을 읽으므로 비용이 있고 I/O 자체의 hard deadline은 없다. 빈번한 상시 polling 및 모든 프로세스 scan에 사용하지 않는다.

## 검증

임시 proc fixture, 실제 자기 proc read와 직접 생성한 child의 자연 종료 후 계측 무효화(지원 커널), 고정 PID 집합, malformed/partial/UID/Tgid/link/FIFO, PID 교체/종료/카운터 역행, 샘플 피크와 일정 제한. Wine/Waydroid 소유 scope 및 실제 앱·GPU·배터리 Wh 실측은 별도.

참조: https://docs.kernel.org/filesystems/proc.html ; https://man7.org/linux/man-pages/man5/proc_pid_stat.5.html
