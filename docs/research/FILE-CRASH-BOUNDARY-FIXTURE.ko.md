# 공개 기술 연구 15 — 파일 저장 중단·게시 경계 검증

2026-12-04 · FILE-T02/T04 · P0 · [파일 트랜잭션 연구](FILE-TRANSACTIONS-AND-DATA.ko.md)
환경: Linux 6.18.64 x86_64, Python 3.13.5, 임시 디렉터리. 실제 별도 프로세스를 지정된 I/O 경계에서 os._exit로 종료하고 부모에서 파일 상태를 관찰했다. 마시멜로의 설치/메모 앱 자체, 실제 전원 장애 또는 물리 디스크 crash durability를 검증한 것은 아니다.

## 1. 공개 OS API에서 가져올 저장 계약

- [rename(2)](https://man7.org/linux/man-pages/man2/rename.2.html): 동일 filesystem의 대상 교체는 이름 관찰 관점에서 원자적이다. 새 이름이 없다는 순간을 다른 프로세스가 보지 않는다는 뜻이지, 전원 손실 이후 데이터 내구성을 보장한다는 뜻이 아니다. RENAME_NOREPLACE와 filesystem 지원 여부를 별도로 검사한다.
- [fsync(2)](https://man7.org/linux/man-pages/man2/fsync.2.html): 파일 fsync만으로 디렉터리 entry가 영속화됐다고 단정할 수 없다. directory fsync도 확인해야 한다.
- [link(2)](https://man7.org/linux/man-pages/man2/link.2.html): 기존 대상 이름을 덮어쓰지 않으며 EEXIST를 반환한다. 동일 filesystem 내 일반 staging 파일의 no-clobber publish 연구에 사용할 수 있으나 디렉터리/다른 filesystem/remote/backend 모두에 적용되는 것은 아니다.
- [QSaveFile](https://doc.qt.io/qt-6/qsavefile.html) 및 [GIO File](https://docs.gtk.org/gio/iface.File.html): 실제 앱에서는 검증된 toolkit/backend 우선, rename과 copy/delete의 차이 및 cancellation 계약을 유지한다.

## 2. 실제 실행 결과

초기 dest 내용 old. child에서 stage를 배타 생성, new 쓰기 후 flush/fsync, 단계별로 중단. parent는 종료 코드, dest 실제 내용, stage 존재를 확인했다.

| 중단 지점 | child exit | dest | stage |
| --- | ---: | --- | --- |
| stage fsync 후, publish 전 | 73 | old | 있음 |
| os.replace 후, directory fsync 전 | 73 | new | 없음 |
| directory fsync까지 완료 | 0 | new | 없음 |

추가 no-clobber fixture에서 stage=new, dest=existing으로 시작하여 os.link(stage,dest)를 요청했다. EEXIST로 거부되었으며 두 파일 모두 그대로 보존됐다. 4개 기대 결과 전부 일치.

## 3. 재현 코드

```python
import os,pathlib,tempfile,subprocess,sys
child='''import os,sys,pathlib
p=pathlib.Path(sys.argv[1]);stage=p/"stage";dest=p/"dest"
f=open(stage,"xb");f.write(b"new");f.flush();os.fsync(f.fileno());f.close()
if sys.argv[2]=="staged":os._exit(73)
os.replace(stage,dest)
if sys.argv[2]=="published":os._exit(73)
fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY);os.fsync(fd);os.close(fd)
'''
for phase in ("staged","published","done"):
    with tempfile.TemporaryDirectory() as d:
        p=pathlib.Path(d);(p/"dest").write_bytes(b"old")
        r=subprocess.run([sys.executable,"-c",child,d,phase])
        actual=(r.returncode,(p/"dest").read_text(),(p/"stage").exists())
        expected={"staged":(73,"old",True),"published":(73,"new",False),
                  "done":(0,"new",False)}[phase]
        assert actual==expected
        print(phase,actual)
with tempfile.TemporaryDirectory() as d:
    p=pathlib.Path(d)
    (p/"stage").write_text("new");(p/"dest").write_text("existing")
    try:
        os.link(p/"stage",p/"dest")
        raise AssertionError("clobber")
    except FileExistsError:pass
    assert (p/"dest").read_text()=="existing" and (p/"stage").read_text()=="new"
```

## 4. 마시멜로 적용

현 설치기 [touch_session.py](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/touch_session.py), 기존 복구 테스트 및 #16의 revision 기반 NotesStore를 유지한다. 파일 앱의 작업 관리자는 다음 구분을 반드시 기록한다.

| 작업 종류 | publish 및 복구 조건 |
| --- | --- |
| 명시적 덮어쓰기 | 사용자가 확인한 destination identity를 재검증; 동일 mount staged replacement; journal과 사용자 데이터 보호 |
| 새 이름으로 복사 | 원자적 no-clobber API를 우선; EEXIST는 충돌 표시, 사용자 확인 없이 overwrite fallback 금지 |
| 다른 filesystem으로 이동 | copy→verify→durability 확인→source 재검증→source 삭제; 중단 시 두 파일 보존 및 partial 상태 |
| 파일 작업 취소 | stage 전/게시 전에는 원본 유지; 게시 이후 취소는 역연산의 안전성 검토 및 명시적 복구 |
| 원격 파일 | backend가 제공하는 실제 atomic/flush/cancel 계약 확인; 모르면 unknown outcome 및 재관찰 |

stage를 남긴 상태와 publish 이후 원본이 변경된 상태가 구분되므로 journal은 **operation ID, stage identity, 원래/새 destination identity, 완료 단계**를 보관한다. 단순 stage 이름 존재 여부만으로 무조건 rollback/삭제하지 않는다. 파일·디렉터리 fsync 실패, source 변경, metadata/ACL, 사용자 동시 변경, 취소 및 앱 종료는 후속 fixture에서 주입한다.

## 5. 후속 검증

FILE-F01: 기존 설치기 journal 및 #16 저장 경로에 동일 failure injection 추가(실제 소스 변경은 별도 PR).
FILE-F02: 동일 mount, 서로 다른 mount, removable storage, remote backend별 계약 및 권한 테스트.
FILE-F03: SIGKILL, 중복 recovery, fsync/ENOSPC/EIO 주입, 기존 파일 사용자 수정 및 rename 경쟁.
FILE-F04: VM 기반 강제 종료·재부팅과 실제 filesystem durability 연구; 현재 fixture의 관측 결과를 전원 장애 보장으로 사용하지 않음.

실행 범위는 프로세스 중단 및 파일 이름 게시의 실제 OS 동작에 한정한다. 기존 마시멜로의 결함을 재현했다거나 완전한 복구 엔진을 구현했다는 뜻은 아니다.
