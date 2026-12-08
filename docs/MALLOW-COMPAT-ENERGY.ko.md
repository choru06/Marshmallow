# Mallow Compat — 기기 전체 배터리 에너지 계측

기존 셸 UPower 표시/전원 정책과 독립적인 명시적 실험 도구. 기존 perf_probe의 프로세스 RSS/CPU와 다른 계측량을 제공한다.

    python3 -B -m apps.compat.energy snapshot
    python3 -B -m apps.compat.energy measure --duration 300 --interval 15

snapshot은 한 번 읽고 끝난다. measure는 사용자가 직접 시작한 foreground 진단으로 10~3600초, 5~60초 간격(최대 721회 샘플, 실제 read 지연 시 전체 경과시간은 더 길어질 수 있음)이다. Ctrl+C 중단 시 부분 결과를 에너지 측정값으로 주장하지 않는다. 앱 실행·종료, 전원 정책 변경, 상주 서비스 및 자동 polling 없음. 명시적 측정 중에만 샘플링한다.

## 에너지 계약

Linux power_supply의 energy_now/energy_full은 µWh, power_now는 µW. Wh/W로 변환. charge_now의 µAh를 Wh로 오인하거나 임의 전압으로 환산하지 않는다. 단일 system battery(명시적 Device scope 제외) 및 확인 가능한 외부 공급 offline + Discharging 상태만 측정. 다중 배터리, charge-only, 외부 전원 unknown/online, 부재, 비표준 장치 경로는 미지원/unknown. power_now 누락은 null. 배터리 잔량이 동일한 경우 실제 소비전력 0이 아니라 gauge resolution 이하이므로 평균 W/Wh를 null로 반환한다.

유효 구간의 시작-끝 energy_now 감소량(Wh), 실제 monotonic 경과시간, 평균 W = 감소 Wh * 3600 / 경과초. 값 증가/충전/외부 공급 상태 변경, 장치 identity나 energy_full 변화, suspend(CLOCK_BOOTTIME vs CLOCK_MONOTONIC 차이 1초 초과) 확인 시 구간 폐기. 순간 power_now 적분 대신 gauge 차이를 사용하되 장치 추정/분해능/보정 오차 존재. 샘플 사이 짧은 전원 연결이나 교체 후 원복은 탐지하지 못할 수 있다. 비원자적 관측이며 정밀 계측기나 안전한 작업 완료 증거가 아니다.

## A/B 권장 절차

동일 장치/배터리 상태/온도/화면 밝기/Hz/네트워크/앱 버전/출력 품질/입력 workload에서 native와 Wine/다른 engine을 각각 실행. 동일 작업의 시작·종료와 계측 구간을 맞추고 최소 3회씩 median과 범위를 비교한다. 이 명령은 앱 완료 시점을 자동 확인하지 않는다. 평균 W가 작아도 더 오래 걸리면 작업 완료 Wh가 증가할 수 있다. 결과는 화면/CPU/GPU/무선/다른 작업 및 계측 자체를 포함한 기기 전체 소비이며 앱 귀속이 아니다. 작업 시간/완료 여부는 별도 기록. GPU/RAPL/PSS/실제 앱 cgroup 추적은 후속.

## 안전/검증

고정 sysfs 속성만 읽고 class symlink가 /sys/devices 아래를 가리키는지 확인, directory FD 기반 nofollow/nonblock read, 최대 64개 공급 장치/256 bytes 속성. 각 샘플의 전원·배터리 상태/용량을 전체 장치 순회 후 다시 확인한다. 장치 경로/inode는 구간 내 검증에만 사용하며 JSON에 장치 이름/시리얼/경로를 내보내지 않는다. 일반 사용자 실행만으로 읽을 수 있는 경우에 동작하며 권한 변경 없음. 외부 공급 unknown은 offline으로 추정하지 않는다. 실제 sysfs 드라이버 I/O 시간 자체는 제한되지 않는다.

합성 sysfs fixture 및 fake monotonic clock 단위 테스트. 실제 배터리/하드웨어의 정확도·전력 절감 및 Wine/Waydroid 비교는 아직 미검증.

공개 계약:
- https://docs.kernel.org/power/power_supply_class.html
- https://github.com/torvalds/linux/blob/master/Documentation/ABI/testing/sysfs-class-power
- https://man7.org/linux/man-pages/man3/clock_gettime.3.html
