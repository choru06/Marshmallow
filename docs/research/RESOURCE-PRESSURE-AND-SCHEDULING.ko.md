# 공개 기술 연구 09 — 자원 압력·스케줄링·렌더 작업 모드

2026-12-04 · RES-01 / R-RES-02 · [전략](../OS-TECHNOLOGY-STRATEGY.ko.md)
범위: Linux 커널/systemd 공개 명세, 독립 PSI 및 상태 모델 계산. 실제 cgroup 변경·스케줄러 로드·부하 생성 없음.

## 1. Linux에서 실제 가능한 제어

| 기술 | 실제 의미 및 적용 |
| --- | --- |
| [cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) cpu.weight | 동일 계층에서 경쟁하는 그룹의 상대 CPU 비중. 유휴 CPU가 있을 때 고정 점유율을 보장하는 값이 아니다. |
| memory.low/high/max | best-effort 보호 / reclaim 및 throttling / 최종 hard limit. 일반 데스크톱의 메모리 부족에 무조건 max를 낮추면 앱 OOM 위험. |
| io.weight | controller·장치·scheduler 지원에 따른 상대 비중. GPU/VRAM 제어가 아님. |
| [PSI](https://docs.kernel.org/accounting/psi.html) | CPU, memory, I/O stall에 대한 some/full 및 누적 total(µs). CPU 사용률 또는 특정 앱의 원인과 같지 않음. |
| [systemd resource control](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html) | CPUWeight, MemoryHigh, IOWeight 등을 service/scope/slice에 설정하는 경로. user manager에서 실제 controller 위임이 필요. |
| [sched_ext](https://docs.kernel.org/6.12/scheduler/sched-ext.html) | BPF scheduler 실험, 오류/정지 시 기본 scheduler 복귀. kernel version·권한·지원 및 실패 안전성 검증이 필요; 일반 사용자 프로필에 기본 활성화 금지. |

macOS QoS, Windows의 foreground/background 정책, SteamOS 성능 UX에서 참고할 것은 workload의 의도와 상태다. Linux의 cpu.weight로 Windows priority나 macOS QoS를 그대로 재현한다고 주장하지 않는다. GPU driver, display refresh, CPU frequency, thermal/power profile은 각각 다른 controller다.

## 2. PSI 모델 직접 계산

1초 구간에서 cpu.some total이 120000µs→240000µs로 증가한 합성 데이터의 stall ratio는 12%이다. 이 값은 해당 구간에 적어도 일부 작업이 자원 때문에 지연된 시간의 비율이며 CPU 사용률 12%가 아니다. avg10/60/300은 커널이 제공하는 다른 시간창의 평균이므로 delta와 동일하게 취급하지 않는다. total 감소·재부팅·cgroup 재생성·timestamp 불일치·표본 누락 시 interval을 폐기하고 새 기준점을 설정한다.

실험용 hysteresis 모델: 10% 이상 3회 연속이면 protect, 4% 이하 5회 연속이면 normal. 1초 간격 합성 샘플 16개를 Python으로 실행했다.

```python
samples=[1,12,13,14,8,4,3,2,12,12,12,1,1,1,1,1]
state="normal"; hi=lo=0
for i,x in enumerate(samples,1):
    hi=hi+1 if x>=10 else 0
    lo=lo+1 if x<=4 else 0
    if state=="normal" and hi>=3:
        state="protect"; print(i,state)
    elif state=="protect" and lo>=5:
        state="normal"; print(i,state)
```

| 구간 | 결과 |
| --- | --- |
| 4번째 sample | protect 진입 |
| 6–8번째 low sample 3개 | protect 유지 |
| 9–11번째 재상승 | protect 유지 |
| 16번째 sample | normal 복귀 |

전환 2회만 발생했다. 이는 제안한 상태 모델의 산술 검증이며 최적 threshold나 데스크톱 성능 측정 결과가 아니다. 실제 적용 전 frame latency/throughput/power baseline으로 값과 샘플 주기를 선정한다. stale/unknown 상태에서는 추가 자동 제어를 금지하며 사용자 의도보다 우선하지 않는다.

## 3. 프로필별 실제 도입

- Balanced: 기존 시스템 정책. 진단 기능은 opt-in; 어떤 app에도 추가 제한을 걸지 않는다.
- Creator: 사용자 선택 render job/앱 및 shell/compositor의 CPU/memory/IO pressure와 render throughput 관찰. 필요한 경우 **해당 마시멜로가 생성한 scope**의 cpu.weight 또는 IOWeight만 실험. Blender 자체 GPU 연산/렌더 품질을 변경하지 않는다. MemoryHigh는 별도 안전성 연구 이후.
- Game: Steam 실행/게임 여부는 명시적 사용자 설정과 실제 process lifecycle로 식별. Steam/Proton 및 Gamescope 기존 기능과 중복하지 않음. 프레임 limiter가 여러 곳에서 동시에 작동하지 않도록 ownership 표 작성. anti-cheat나 게임 프로세스 우회 없음.
- Quiet/Battery: OS에서 노출한 실제 power profile만 선택, reduced motion과 독립. GPU 효과 품질 저하와 화면 밝기 변화는 사용자에게 표시. 사용자의 이후 변경값을 무조건 복원하지 않는다.

## 4. 측정 및 출시 gate

동일 장비·kernel·driver·compositor·renderer·scene·render engine·화면 배율/Hz로 baseline과 실험군을 각 3회 이상 실행한다. shell/compositor frame p95/p99, 입력 latency(측정 가능 시), 렌더 완료 시간/throughput, CPU/PSS/PSI, GPU와 전력(실제 지원 시), 온도 조건, policy 전환 횟수 및 실패 이유. 저사양 iGPU와 dGPU, 배터리/AC를 분리한다. 평균 FPS만으로 UI responsiveness를 단정하지 않는다.

RES-P01: read-only PSI 파서와 timestamp/reset/unknown fixture, 사용자 동의 진단.
RES-P02: 앱/서비스 scope 및 controller capability 탐지; 미지원이면 기능 비활성.
RES-P03: 실제 renderer workload baseline, 응답성/throughput trade-off 평가.
RES-P04: bounded CPU/IO weight opt-in 정책, 종료·실패·수동 변경 우선 및 원복 검증.
RES-P05: GPU telemetry/VRR/전력은 vendor API 및 compositor 검증 별도.
RES-P06: sched_ext는 별도 장비와 기존 kernel fallback·안정성 시험이 있는 장기 연구로 유지.

이번에는 합성 PSI 산식과 hysteresis만 실행했다. 실제 cgroup/스케줄러/전원 설정을 변경하지 않았다.
