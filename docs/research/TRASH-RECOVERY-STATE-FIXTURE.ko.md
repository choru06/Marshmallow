# 공개 기술 연구 68 — 휴지통·복원 중단 경계 및 통합 정책

2026-12-07 · FILE-T06 / COPY-I04. main a976818edd3e0feafc6a40641b68d28797fbe3db 기준. [#484](https://github.com/choru06/Marshmallow/pull/484)는 전용 저장소, [#486](https://github.com/choru06/Marshmallow/pull/486)→[#495](https://github.com/choru06/Marshmallow/pull/495)→[#505](https://github.com/choru06/Marshmallow/pull/505)는 표준 home trash 저장 형식의 제한된 backend/UI/최대 100개 순차 이동. [#514](https://github.com/choru06/Marshmallow/pull/514)는 #475를 최신 탭 구현에 이식하는 별도 후보. 중복 저장소 또는 파일 작업 UI를 병합하지 않는다.

## 실제 소스와 계약

[#486 files_trash.py @8a630b9](https://github.com/choru06/Marshmallow/blob/8a630b96f893a9765c1ae24299b969952cd201eb/apps/native/files_trash.py) blob dcc6964770cfcd4f5470f9c3c3bcbdb36fc3f677: 배타적 .trashinfo 생성, 파일 fsync와 info directory fsync, source identity 재확인, renameat2(RENAME_NOREPLACE), 세 directory sync. restore는 실제 rename 및 parent/files sync 성공 이후에만 info 제거. X-Marshmallow-Parent로 원래 directory identity 보존. 다른 앱의 항목을 자동 처리하지 않는다. [Trash specification](https://specifications.freedesktop.org/trash/latest/)의 home trash 및 Path/DeletionDate는 상호운용 참고이며, 이 구현이 전체 규격이나 모든 mount를 지원하는 것은 아니다.

| 선택 | 현재 제약 |
| --- | --- |
| #484 private trash | 다른 desktop과 분리, UUID/JSON 복구 기록, hardlink 제외, 동일 FS |
| #486 standard-format home trash | 표준 위치 및 .trashinfo, 마시멜로 생성 항목만 restore, 홈 내부/동일 FS |
| #505 batch | 각 파일 단위 commit, 첫 오류·취소 시 중지, 전체 원자적 rollback 없음 |

## 실제 중단 fixture

Linux 6.18.64, Python 3.13.5. 독립 child에서 임시 directory의 payload를 이동·복원하며 os._exit(73)으로 각 지점에서 종료. 원본과 payload 중 정확히 하나만 남고 모든 지점에서 inode가 일치함을 확인했다.

| 중단 지점 | 원본 | trash payload | info | exit |
| --- | --- | --- | --- | ---: |
| metadata sync 직후 | 있음 | 없음 | 있음 | 73 |
| 이동 직후, directory sync 전 | 없음 | 있음 | 있음 | 73 |
| 이동 directory sync 후 | 없음 | 있음 | 있음 | 73 |
| 복원 sync 후, info 삭제 전 | 있음 | 없음 | 있음 | 73 |
| info 삭제 및 sync 후 | 있음 | 없음 | 없음 | 0 |

첫째와 넷째 상태는 관측 구조가 동일하다. 단순 info-only 기록으로 미이동인지 이미 복원했는지 확정하지 못한다. 원본이 다른 내용으로 교체될 수도 있다. 이를 자동 삭제/재이동할 권한으로 해석하지 않는다.

```python
import os,sys,pathlib,subprocess,tempfile
code=r'''
import os,sys,pathlib,urllib.parse
p=pathlib.Path(sys.argv[1]);stage=int(sys.argv[2]);src=p/'source'
data=p/'files'/'id';info=p/'info'/'id.trashinfo'
def sync(p):
    fd=os.open(p,os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
with info.open('x') as f:
    f.write('[Trash Info]\nPath='+urllib.parse.quote(str(src),safe='/')+'\nDeletionDate=2026-12-07T00:00:00\n')
    f.flush();os.fsync(f.fileno())
sync(info.parent)
if stage==1:os._exit(73)
os.rename(src,data)
if stage==2:os._exit(73)
sync(p);sync(data.parent)
if stage==3:os._exit(73)
os.rename(data,src);sync(p);sync(data.parent)
if stage==4:os._exit(73)
info.unlink();sync(info.parent)
'''
for stage in range(1,6):
    with tempfile.TemporaryDirectory() as d:
        p=pathlib.Path(d);(p/'source').write_text('payload')
        (p/'files').mkdir();(p/'info').mkdir()
        ino=(p/'source').stat().st_ino
        rc=subprocess.run([sys.executable,'-S','-c',code,d,str(stage)]).returncode
        exists=[(p/x).exists() for x in ['source','files/id','info/id.trashinfo']]
        assert sum(exists[:2])==1
        assert (p/('source' if exists[0] else 'files/id')).stat().st_ino==ino
        print(stage,rc,exists)
```

이 fixture는 통제된 빈 목적지에서 일반 rename을 사용했으며 원본 #486/#484 함수, NOREPLACE 경쟁, 실제 전원 장애를 시험하지 않았다. [fsync(2)](https://man7.org/linux/man-pages/man2/fsync.2.html) 의미와 관측 가능성은 실제 durability 보장과 구분한다.

TRASH-R01: 한 저장소/복원 계약을 선정하고 home 및 외장 volume 지원을 명시. 기존 private 저장소가 배포된 경우 별도 opt-in migration, 자동 이동/삭제 금지.
TRASH-R02: orphan info/payload, collision, parent replacement, concurrent writer, EXDEV 및 ENOSPC/fsync fault. 실제 처리된 파일·미시도·상태 확인 필요를 구분. unknown 상태에 자동 재실행 금지.
TRASH-R03: #514 탭 snapshot 및 #505 승인/순차 작업과 통합. 완료 이후 쓰기 token 무효화, 복원 충돌 시 payload 보존. Undo를 전체 rollback으로 표시하지 않는다.
TRASH-R04: 실제 desktop의 trash interoperability, Qt/Wayland, crash recovery 및 별도 VM power-loss. 사용자 파일은 사용하지 않았다.
