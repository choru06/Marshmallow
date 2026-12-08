# 공개 기술 연구 56 — 파일 관리자 쓰기 작업과 디렉터리 FD 수명

2026-12-07 · FILE-H04 / FILE-T06. 신규 [#456](https://github.com/choru06/Marshmallow/pull/456) head 012ceae2847c7810b61d43e0c1791175121389cf. 기존 [연구 52](FILE-OPEN-DESCRIPTOR-HANDOFF.ko.md)의 읽기/외부 앱 전달과 달리 이번은 파일 이름 변경/새 폴더의 쓰기 계약이다.

## 실제 코드

[#456 files_mutations.py](https://github.com/choru06/Marshmallow/blob/012ceae2847c7810b61d43e0c1791175121389cf/apps/native/files_mutations.py) blob 6b9e76ce07d3ec7c91556b35710ebe341b6d7328. validate_name의 제한, open_directory에서 절대 경로/O_DIRECTORY/O_NOFOLLOW/fstat+lstat identity 검증, mkdir(dir_fd=fd), rename_entry의 일반 파일/디렉터리 identity 확인과 renameat2(RENAME_NOREPLACE). 해당 source의 주석과 PR 설명에서 source stat 이후 경합 및 외부 directory 이동을 완전히 차단하지 못한다고 이미 인정했다. 기존 동일 target 덮어쓰기 금지와 UI snapshot token 계약을 보존한다.

## 실제 Linux 독립 실험

Linux 6.18.64, Python 3.13.5, ctypes libc renameat2. 임시 폴더 하나를 열고 외부에서 이름을 이동, 원래 경로에 동일 이름의 새 디렉터리를 만든 뒤 열린 FD를 기준으로 작업했다.

| 작업 | 실제 관측 |
| --- | --- |
| dirfd 상대 rename | 이동된 원래 폴더의 old → renamed |
| 원래 이름에 새로 만든 폴더 | old 내용 new 그대로 |
| mkdir(dir_fd=fd) | 이동된 원래 폴더에 생성 |
| 존재하는 target으로 no-replace | EEXIST, 기존 target 내용 보존 |

```python
import os,tempfile,pathlib,ctypes,errno
with tempfile.TemporaryDirectory() as d:
    p=pathlib.Path(d);folder=p/'original';folder.mkdir();(folder/'old').write_text('old')
    fd=os.open(folder,os.O_DIRECTORY|os.O_RDONLY|os.O_CLOEXEC)
    try:
        folder.rename(p/'moved');folder.mkdir();(folder/'old').write_text('new')
        libc=ctypes.CDLL(None,use_errno=True);rename=libc.renameat2
        rename.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];rename.restype=ctypes.c_int
        assert rename(fd,b'old',fd,b'renamed',1)==0
        assert (p/'moved'/'renamed').read_text()=='old' and (folder/'old').read_text()=='new'
        os.mkdir('created',dir_fd=fd)
        assert (p/'moved'/'created').is_dir() and not (folder/'created').exists()
        (p/'moved'/'target').write_text('existing')
        assert rename(fd,b'renamed',fd,b'target',1)==-1 and ctypes.get_errno()==errno.EEXIST
        assert (p/'moved'/'target').read_text()=='existing'
    finally:os.close(fd)
```

[renameat2(2)](https://man7.org/linux/man-pages/man2/rename.2.html): dirfd 상대 이름은 열린 디렉터리를 기준으로 해석하고 RENAME_NOREPLACE의 destination no-clobber는 원자적이다. 그러나 사용자가 확인한 **이름 경로**와 열린 **디렉터리 객체**는 같은 보장이 아니다. 실제 #456 함수 내부에 경쟁 상황을 주입하지 않았으므로 그 구현의 결함을 재현한 것이 아니다. 의도된 객체 계약을 별도로 결정해야 한다.

## 적용 및 다음 gate

FILE-M01: 사용자에게 열린 폴더 identity 및 현재 표시 path를 함께 묶고 parent 이동/교체가 감지되면 쓰기 요청을 보류하고 새 snapshot으로 다시 확인. 마지막 재검증도 이후 race를 완전히 없애지 않는다는 한계 표시.
FILE-M02: #454 탭 별 navigation generation 및 #443 preview 취소와 통합. 시작하지 않은 작업은 폐기하고 이미 실행한 쓰기는 결과/원본 postcondition 확인. 새 목록 조회 실패를 작업 실패/rollback과 혼동하지 않는다.
FILE-M03: destination 충돌·symlink/FIFO·source 변경·parent rename·filesystem no-replace 미지원, 성공 후 refresh 오류, 즐겨찾기 경로 stale, 실제 Qt F2/취소 및 탭 이동. 기존 이름이나 파일 내용 자동 변경 금지.
FILE-M04: 향후 복사/이동/휴지통/Undo와 crash durability를 별도 설계. 현재 mkdir/rename은 overwrite 방지이지 전원 장애 내구성 보장이 아니다. 같은 파일에 대해 여러 작업을 병렬 수행하지 않는다.

실제 임시 파일시스템 syscall의 독립 검증만 수행. 기존 #456 생산 모듈/Qt/실제 사용자 파일 미실행.
