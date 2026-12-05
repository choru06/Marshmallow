# 공개 기술 연구 37 — 실제 PSS/RSS 메모리 계측 기준선

2026-12-04 · RES-P01 / CACHE-03/04 · [텍스처 수명 연구](TEXTURE-CACHE-RESOURCE-LIFETIME.ko.md)
Linux 6.18.64, Python 3.13.5. 별도 child의 32 MiB bytearray 할당 및 페이지 접근 전후 /proc/PID/smaps_rollup을 읽었다. 실제 마시멜로/Qt/GPU 메모리 사용량이 아니다.

## 실제 관측

| 지표 (KiB) | 할당 전 | 할당 후 | 증가 |
| --- | ---: | ---: | ---: |
| RSS | 95316 | 128096 | 32780 |
| PSS | 82359 | 115139 | 32780 |
| Private_Dirty | 77088 | 109868 | 32780 |

32 MiB=32768 KiB. 이번 측정에서 32780 KiB(약 32.012 MiB) 증가했다. 차이 12 KiB는 런타임/페이지 등의 영향이 포함된 관측값이며 원인을 분리 측정하지 않았다. 초기 절대 사용량은 이 연구 환경의 Python 프로세스 특성이므로 제품 목표치로 사용하지 않는다.

[Linux proc filesystem 문서](https://docs.kernel.org/filesystems/proc.html)는 RSS를 실제 상주 페이지, PSS를 공유 페이지의 비례 몫을 포함한 값으로 구분한다. smaps_rollup은 mapping의 집계값이다. GPU device memory 및 실제 compositor allocation을 전부 포함한다고 가정하지 않는다. PSS는 공유 상대의 변화에도 달라질 수 있다.

## 재현

```python
import subprocess,sys,pathlib
p=subprocess.Popen([sys.executable,'-u','-c',
    'import sys;print("ready");sys.stdin.readline();'
    'x=bytearray(32*1024**2);x[::4096]=b"x"*(len(x)//4096);'
    'print("allocated");sys.stdin.readline()'],
    stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
def mem():
    return {l.split(':')[0]:int(l.split()[1])
            for l in pathlib.Path(f'/proc/{p.pid}/smaps_rollup').read_text().splitlines()
            if l.startswith(('Rss:','Pss:','Private_Dirty:'))}
try:
    assert p.stdout.readline().strip()=='ready';a=mem()
    p.stdin.write('\n');p.stdin.flush()
    assert p.stdout.readline().strip()=='allocated';b=mem()
    print('before KiB',a,'after KiB',b,'delta',{k:b[k]-a[k] for k in a})
    p.stdin.write('\n');p.stdin.flush();assert p.wait(timeout=2)==0
finally:
    if p.poll() is None:p.kill();p.wait()
```

단일 child 및 한 번의 전후 샘플이다. 반복 할당/해제, allocator fragmentation, 장시간 누수, 실제 cache hit/miss, GPU 메모리는 시험하지 않았다. read 권한이 없는 PID에 대해서는 unavailable로 처리하고 root 권한 요구하지 않는다.

## 마시멜로 측정 계획

- shell, compositor, Rust/Python bridge, MallowKit, AI/preview worker를 역할별로 구분. 동일 PID가 재사용되면 다른 process identity/generation으로 기록. 프로세스 그룹의 RSS 합을 전체 고유 메모리로 취급하지 않는다.
- 동일 hardware/Qt/driver/scene 및 화면 배율에서 idle, launcher open/close, 테마 교체, 여러 출력, texture preview, suspend/resume, daemon restart를 반복. warm-up 및 cooldown 정의. 각 시점 PSS/RSS/Private_Dirty, open FD, child count, cache counts/bytes, IPC rate와 frame p95/p99를 함께 기록.
- visible active resource와 cache resident를 구분하고 QSG/renderer lifecycle은 기존 연구 27대로 검증. memory leak 판정은 warm-up/retained cache/allocator 재사용과 구별하고 반복 후 baseline 회복 여부 및 증가 추세를 관찰.
- PSI는 별도 pressure 지표, 메모리 점유량 자체가 아니다. [연구 09](RESOURCE-PRESSURE-AND-SCHEDULING.ko.md)의 read-only pressure 모델과 연결. memory limit나 scheduler를 자동 변경하지 않는다.
- RES-M01: 동일 장비에서 baseline ≥3회. RES-M02: 1/10/100 반복 및 24시간, 실패/재접속 후 PSS/FD/child 누적. RES-M03: 실제 Qt scene graph texture/frame log와 aggregate budget 대조, 실제 GPU memory metric이 없으면 unknown.

이번 실험은 Linux의 실제 PSS/RSS 읽기 및 합성 resident allocation에 한정된다. 제품의 메모리 누수나 최적 목표치를 확정한 것이 아니다.
