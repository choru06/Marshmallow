# 공개 기술 연구 44 — 실제 Compat 자원 정책과 cgroup 메모리 여유량

2026-12-04 · RES-P01/P02 / COMPAT-T03 · [연구 09](RESOURCE-PRESSURE-AND-SCHEDULING.ko.md)
#18 최신 [ab34848 resources.py](https://github.com/choru06/Marshmallow/blob/ab34848abdc0ee43c8dc9da63713d2aba33fb4d1/apps/compat/resources.py). Linux 6.18.64, Python 3.13.5. connector에서 원본을 조회하여 임시 파일로 옮겼고 git hash-object=a4f5816331d8a929088df82bfcca0e2c33a5fe26 (4665 bytes), core.py=bd5e1286110cd0ab8086a08067f6e8245c540047 일치. 기존 one-shot host budget 및 pure IdleEvidence는 유지한다.

## 실제 독립 18/18 판정

| 시험 | 결과 |
| --- | --- |
| 정상 MemTotal/MemAvailable | 8000/2000 MiB |
| duplicate MemTotal | None |
| peak 미지정 | unknown |
| peak 1500+reserve 512, available 2000 | margin -12 |
| peak 1488+reserve 512 | estimated-headroom |
| bool peak | CompatError |
| 모든 유휴 조건 충족 | offer-graceful-stop |
| exclusive/owned/ready_idle false 각각 | keep (3개) |
| leases=1 및 bool false 각각 | keep (2개) |
| background_work unknown | keep |
| opt-in false | keep |
| threshold 이전 / threshold 0 | keep (2개) |
| battery_saver false, pressure false | keep |
| battery_saver false, sustained_pressure true | offer-graceful-stop |

실제로 어떤 앱/서비스도 멈추거나 cgroup/전원 설정을 변경하지 않았다. idle_offer는 기존 코드의 권고 계약일 뿐 실제 supervisor가 아니다.

## 실제 동일 환경의 메모리 정보 (한 시점)

| 관측 | 값 |
| --- | ---: |
| read_host_memory() MemTotal | 5947 MiB |
| read_host_memory() MemAvailable | 4743 MiB |
| /proc/self/cgroup | 0::/ |
| /sys/fs/cgroup/memory.max | 4294967296 bytes (4096 MiB) |
| /sys/fs/cgroup/memory.current | 590995456 bytes (약 563.62 MiB) |
| 단순 max-current | 약 3532.38 MiB |

host available 4743 MiB와 노출된 cgroup limit/current의 차분 3532.38 MiB는 약 1210.62 MiB 차이가 난다. 한 번의 순차 읽기에서 얻은 수치이며 시간 변화, reclaim, swap, ancestor limit/namespace, 다른 process의 동시 할당을 포함하지 않는다. max-current는 보수적 참고 숫자일 뿐 정확한 추가 할당 가능량 또는 admission guarantee가 아니다. 원본 resources.py는 이미 advisory_only 및 cgroup_limit_checked=False를 명시하므로 현재 결함으로 분류하지 않는다.

```python
from apps.compat import resources as r
from apps.compat.core import CompatError
from dataclasses import replace
from pathlib import Path
assert r.parse_meminfo('MemTotal: 8192000 kB\nMemAvailable: 2048000 kB')==(8000,2000)
assert r.parse_meminfo('MemTotal: 1024 kB\nMemTotal: 1024 kB\nMemAvailable: 0 kB') is None
assert r.assess_budget((8000,2000),None,512)['status']=='unknown'
assert r.assess_budget((8000,2000),1500,512)['margin_mib']==-12
assert r.assess_budget((8000,2000),1488,512)['status']=='estimated-headroom'
try:r.assess_budget((8000,2000),True,512);raise AssertionError
except CompatError:pass
x=r.IdleEvidence(owned=True,exclusive=True,ready_idle=True,leases=0,
                 background_work=False,user_opt_in=True,idle_seconds=120,idle_threshold=120,battery_saver=True)
assert r.idle_offer(x)=='offer-graceful-stop'
for k,v in [('exclusive',False),('owned',False),('ready_idle',False),('leases',1),
            ('leases',False),('background_work',None),('user_opt_in',False),
            ('idle_seconds',119),('idle_threshold',0),('battery_saver',False)]:
    assert r.idle_offer(replace(x,**{k:v}))=='keep'
assert r.idle_offer(replace(x,battery_saver=False,sustained_pressure=True))=='offer-graceful-stop'
print(r.read_host_memory())
for f in ['/proc/self/cgroup','/sys/fs/cgroup/memory.max','/sys/fs/cgroup/memory.current']:
    try:print(f,Path(f).read_text().strip())
    except OSError:print('unavailable')
```

## 다음 gate

[Linux cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html)의 memory.current는 cgroup 및 descendants 사용량, memory.max는 hard limit, memory.high는 reclaim/throttle 경계다. [PSI](https://docs.kernel.org/accounting/psi.html) stall과 RSS/PSS는 별도다. 현재 /proc/self/cgroup + mountinfo로 실제 cgroup 경로와 controller, 볼 수 있는 ancestor의 제한을 확인하고 max 또는 unavailable을 구분한다. host available과 scope estimate를 별도 표시한다. read-only 진단부터 진행하며 모르는 경우 자동 허가/차단/종료 금지.

RES-C01: 실제 cgroup hierarchy/namespace/ancestor/limit 및 'max' parsing fixture. RES-C02: 예상 peak는 엔진별 고정 추측 대신 실제 workload/환경별 계측, 이미 실행 중인 shared runtime과 incremental peak 구분. RES-C03: trusted supervisor lease/background work/owner readiness와 사용자 확인을 연결. RDP/Wine/Steam/Waydroid 등 외부 또는 공유 세션은 건드리지 않음. RES-C04: GPU/VRAM/PSI·동시 실행·배터리 실측 및 실제 앱 호환성 평가.

이번 실험은 실제 Python 원본 및 실제 read-only 메모리 조회이며 scheduler/OOM/종료 동작 또는 제품 성능 측정이 아니다.
