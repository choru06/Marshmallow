# 공개 기술 연구 69 — 실제 썸네일 작업 큐 및 탭 쓰기 승인 무효화

2026-12-07 · CACHE-02 / FILE-M02 / CR-V02. Linux 6.18.64, Python 3.13.5. 다음 실제 원본을 connector에서 조회 후 임시 파일에 옮기고 git hash-object로 정확한 일치 확인 후 실행했다.

| 원본 | blob |
| --- | --- |
| [#509 files_thumbnail_window.py @d5795ff](https://github.com/choru06/Marshmallow/blob/d5795ff76bf6319c63a4341f41ee4ad2315b0eae/apps/native/files_thumbnail_window.py) | 04a7bfae50133ea7557dfa94bb05ce99ad536cb1 |
| [#514 files_operation_tabs.py @754f578](https://github.com/choru06/Marshmallow/blob/754f57858bcb2f0342f64ca972ddfac90ae95b4e/apps/native/files_operation_tabs.py) | 5d1e166d4ba4d78beb1922f9e5205554ddb59e01 |

## 실제 추가 14/14 assertion

| 시험 | 관측 |
| --- | --- |
| 5000개 요청 | visible 48개 |
| 단일 pending | 추가 제출 없음 |
| reset 후 이전 작업 진행 중 | 새 작업 기다림 |
| 이전 generation 완료 | 폐기 |
| 새 generation | 이전과 다름 |
| 잘못된 job 완료 | pending 유지 |
| 96KiB 초과 source | 빈 결과, 자동 재시도 없음 |
| 동일 경로 새 identity | 새 작업 |
| 실제 PNG data URL | 수락 |
| prefix 형식만 맞는 비 PNG 문자열 | 수락: queue shape gate임 |
| 공유된 기존 snapshot | 보존 |
| 두 탭 새 mapping | 서로 독립 |
| 읽기 rows | 같은 객체 보존 |
| 쓰기 directory/file identities | 모두 무효화 |

실제 NumPy seed42 무작위 128×128 RGBA를 Pillow로 PNG 저장: PNG 65,789 bytes, data URL ASCII 87,742 bytes, decoded RGBA 65,536 bytes. 이 입력에서는 96KiB cap에 들어왔다. 모든 PNG가 이 크기라는 뜻은 아니다. 48×96KiB=4.5MiB의 최대 표시 문자열 payload 및 8MiB cache는 Python/Qt 객체, CPU decode, GPU texture, 복사·공유에 따른 전체 RSS 상한이 아니다.

```python
from types import SimpleNamespace
from files_thumbnail_window import ThumbnailWindow,MAX_SOURCE
from files_operation_tabs import invalidate_operation_snapshots
import io,base64,numpy as np
from PIL import Image
w=ThumbnailWindow();keys=[(f'p{i}',1) for i in range(5000)]
assert w.set_visible(keys) and len(w.visible)==48
a=w.next_job();assert w.next_job() is None
w.reset();w.set_visible([keys[0]]);assert w.next_job() is None
assert not w.finish(a,'data:image/png;base64,AA==') and w.source('p0')==''
b=w.next_job();assert b[0]!=a[0]
assert not w.finish(a,'') and w.pending==b
assert w.finish(b,'data:image/png;base64,'+'A'*MAX_SOURCE) and w.source('p0')=='' and w.next_job() is None
w.set_visible([('p0',2)]);c=w.next_job();assert c[1]==('p0',2)
rng=np.random.default_rng(42)
im=Image.fromarray(rng.integers(0,256,(128,128,4),dtype=np.uint8))
buf=io.BytesIO();im.save(buf,format='PNG')
url='data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode()
assert w.finish(c,url) and w.source('p0')==url
print(len(buf.getvalue()),len(url))
w.set_visible([('p1',1)]);c=w.next_job()
assert w.finish(c,'data:image/png;base64,not-a-png') and w.source('p1').endswith('not-a-png')
shared={'directoryIdentity':(1,2),'mutationIdentities':{'x':(3,4)},'rows':[{'name':'x'}]}
a=SimpleNamespace(snapshot=shared);b=SimpleNamespace(snapshot=shared)
invalidate_operation_snapshots([a,b])
assert shared['directoryIdentity']==(1,2) and shared['mutationIdentities']=={'x':(3,4)}
assert a.snapshot is not b.snapshot and a.snapshot is not shared and a.snapshot['mutationIdentities'] is not b.snapshot['mutationIdentities']
assert a.snapshot['rows'] is shared['rows'] and b.snapshot['rows'] is shared['rows']
assert all(t.snapshot['directoryIdentity'] is None and t.snapshot['mutationIdentities']=={} for t in (a,b))
```

## 적용 gate

THUMB-W01: #490 BLEND 내장 썸네일과 #509 48개 가시 셀/단일 worker 유지. queue finish는 data URL shape만 검사한다. 실제 decode 및 trust는 upstream image preview worker의 계약으로 확인하며 queue의 수락을 PNG 검증으로 보고하지 않는다. 실제 Blender 버전별 파일, 압축 형식, decoder timeout/size budget은 별도.
THUMB-W02: stale job 후 worker error/exception/shutdown에서도 pending 해제, generation 및 identity 검증. 실제 host/Qt 호출 경로는 이번 실행 범위 밖.
THUMB-W03: #514가 읽기 rows를 공유하는 계약 유지; rows를 in-place 수정하지 않는다. 탭별 읽기 목록 freshness와 쓰기 허가를 구분하며 외부 변경·F5·복사/이동/휴지통 이후 정확한 토큰/selection invalidation.
THUMB-W04: 실제 QML 격자 120+ 파일, 빠른 scroll/탭 전환, RAM/PSS/GPU texture bytes 및 readback timing. 두 순수 Python 모듈만 실행했으며 실제 Qt/Blender/전체 CI는 미검증.
