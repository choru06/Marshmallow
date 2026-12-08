# 공개 기술 연구 62 — 두 파일 복사 후보의 게시·내구성·희소 데이터 비교

2026-12-07 · FILE-T02/T06. [#461](https://github.com/choru06/Marshmallow/pull/461) head 31f3ffedc6f09b5b1a67994aef38c594cabca417, [#463](https://github.com/choru06/Marshmallow/pull/463) head 9b6c10740cbb08d330177fa3b8afd1861d4583c7. 둘 다 main 기반으로 같은 9개 경로 및 copy UI를 수정한다. 별개 기능처럼 중복 병합하지 않는다. 두 원본의 files_copy.py를 읽었다: #461 blob eda3e19b6cf04aa2e08a0af25daa7f717be2d710, #463 blob a0c17ba4b5cc338dbcd8bbab1609ceefff6b7e5a.

| 경계 | #461 | #463 |
| --- | --- | --- |
| staging | O_TMPFILE 익명 inode | 0700 임시 폴더/data |
| 게시 | /proc/self/fd를 follow한 hard link | dirfd 상대 hard link |
| 원본 확인 | 열린 FD identity 두 번 | FD 및 마지막 pathname identity |
| 대상 확인 | 열린 directory identity | 열린 FD 및 마지막 pathname identity |
| 파일 fsync | yes | yes |
| 게시 뒤 directory fsync | yes, 오류 시 published-unsynced | copy_file 내 호출 없음 |
| 게시 후 cleanup | fd close | unlink/rmdir, 실패 warning |
| crash 전 잔여물 | 미게시 anonymous fd close로 제거 | staging 디렉터리 잔류 가능 |
| 내용/메타데이터 | bytes만, 최대 0600 | bytes만, 최대 0600 |

#461의 열린 객체 계약과 #463의 마지막 pathname 검사는 모두 TOCTOU 완전 방지가 아니다. #463 전체 호스트/UI에서 directory sync가 별도 수행되는지는 이번 범위 밖이며 위는 copy_file 본문에 대한 비교. 각 PR의 로컬 테스트 보고를 독립 재실행하지 않았다.

## 실제 OS 실험

Linux 6.18.64, Python 3.13.5, 임시 filesystem. libc linkat(AT_SYMLINK_FOLLOW)로 익명 파일을 게시.

| 관측 | 값 |
| --- | --- |
| O_TMPFILE write+fsync 후 게시 전 nlink | 0, directory 비어 있음 |
| 게시 후 nlink 및 내용 | 1, cream |
| 같은 이름으로 재게시 | EEXIST(17), 기존 보존 |
| 새 익명 파일을 publish 없이 close | 잔여 filename 없음 |

추가로 16MiB sparse 원본(마지막 byte에 X 기록)과 1MiB chunk 일반 read/write copy를 비교했다. SHA-256 동일, logical size 둘 다 16,777,216 bytes. st_blocks×512는 원본 4096 bytes, 복사본 16,777,216 bytes. 이 환경의 allocation 관측값이며 compression/dedupe/sparse filesystem 일반 성능이 아니다. 3D cache/VM image 등 대형 희소 파일에서 bytes-only copy가 논리적으로 맞아도 실제 디스크 요구가 크게 늘 수 있다.

```python
import os,ctypes,tempfile,pathlib,hashlib
l=ctypes.CDLL(None,use_errno=True);f=l.linkat
f.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_int];f.restype=ctypes.c_int
with tempfile.TemporaryDirectory() as d:
    p=pathlib.Path(d);df=os.open(p,os.O_RDONLY|os.O_DIRECTORY)
    try:
        tmp=os.open('.',os.O_TMPFILE|os.O_WRONLY,0o600,dir_fd=df)
        try:
            os.write(tmp,b'cream');os.fsync(tmp)
            assert os.fstat(tmp).st_nlink==0 and not list(p.iterdir())
            assert f(-100,f'/proc/self/fd/{tmp}'.encode(),df,b'out',0x400)==0
            assert os.fstat(tmp).st_nlink==1 and (p/'out').read_bytes()==b'cream'
            assert f(-100,f'/proc/self/fd/{tmp}'.encode(),df,b'out',0x400)==-1
            assert ctypes.get_errno()==17
        finally:os.close(tmp)
        tmp=os.open('.',os.O_TMPFILE|os.O_WRONLY,0o600,dir_fd=df)
        os.write(tmp,b'cancelled');os.close(tmp);assert sorted(x.name for x in p.iterdir())==['out']
        src=p/'sparse';dst=p/'dense'
        with src.open('wb') as s:s.seek(16*1024**2-1);s.write(b'X')
        with src.open('rb') as s,dst.open('wb') as t:
            while b:=s.read(1024**2):t.write(b)
        print([(x.stat().st_size,x.stat().st_blocks*512) for x in (src,dst)],
              hashlib.sha256(src.read_bytes()).digest()==hashlib.sha256(dst.read_bytes()).digest())
    finally:os.close(df)
```

[open(2)](https://man7.org/linux/man-pages/man2/open.2.html)의 O_TMPFILE은 filesystem 지원 필요, [fsync(2)](https://man7.org/linux/man-pages/man2/fsync.2.html)의 directory entry durability는 file fsync와 별도. [lseek(2)](https://man7.org/linux/man-pages/man2/lseek.2.html)의 SEEK_DATA/SEEK_HOLE는 filesystem별 의미 및 지원 차이가 있다. reflink/copy_file_range 등의 최적화는 실제 capability와 메타데이터 계약을 검증한 뒤 선택한다.

## 통합 권고

COPY-I01: 한 개 copy API/worker/UI를 선정. #461 anonymous staging 및 published-unsynced 상태를 우선 검토하되 #463의 마지막 path 검증과 안전한 named stage의 호환성 장점 비교. fallback은 동일 no-clobber/cleanup/durability 계약을 증명했을 때만.
COPY-I02: 실제 target filesystem에서 O_TMPFILE/link 지원, ENOSPC/EDQUOT/EIO, partial write, cancel before/after publish 및 directory fsync fault. 게시 후 오류를 원본 rollback 또는 미게시 실패로 표현하지 않는다.
COPY-I03: sparse allocation 및 3D 제작 대형 파일, 진행률의 logical bytes와 disk usage 구분. metadata preservation은 명시 계약 전에는 지원하지 않는다고 표시.
COPY-I04: #454 탭/#456 rename/#443 cancellation 통합, UI snapshot generation, 정확한 clipboard scope, 외부 변경 후 새로고침. 기존 source/target 삭제 금지.

이번은 두 후보 정적 비교와 독립 실제 Linux syscall/파일 allocation 검증이다. Qt나 실제 원본 함수 및 전원 장애는 검증하지 않았다.
