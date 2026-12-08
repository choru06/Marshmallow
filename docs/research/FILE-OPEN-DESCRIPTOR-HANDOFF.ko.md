# 공개 기술 연구 52 — 파일 열기에서 descriptor와 외부 앱 handoff의 경계

2026-12-07 · FILE-T06 / COMPAT-ID01 / CR-V02. [연구 43](COMPAT-PLAN-IDENTITY-FIXTURE.ko.md)과 연결. 기준 [#442](https://github.com/choru06/Marshmallow/pull/442) head 32f82f3d1ce92b33969414509f3a0f8e71a1d59c.

## 실제 코드

[#442 files_open.py](https://github.com/choru06/Marshmallow/blob/32f82f3d1ce92b33969414509f3a0f8e71a1d59c/apps/native/files_open.py) blob ce08d87a190e749312151d1764865cb54675ca91은 O_PATH|O_NOFOLLOW, fstat 일반 파일/실행 bit/지원 suffix/expected identity, /proc/self/fd/pinned read, 4096-byte prefix, 읽기 전후 fstat 및 lstat 대조 뒤 fd를 닫고 path 반환. [files_preview.py](https://github.com/choru06/Marshmallow/blob/32f82f3d1ce92b33969414509f3a0f8e71a1d59c/apps/native/files_preview.py)의 identity는 dev/ino/size/mtime_ns/ctime_ns. PR 설명에 Qt QDesktopServices.openUrl로 기본 앱에 전달하며 외부 앱의 재open 경합은 완전히 막지 못한다고 이미 명시돼 있다. 새로운 구현에서 이 제한을 숨기지 않는다.

## 실제 OS 동작 시험

Linux 6.18.64, Python 3.13.5, 임시 합성 텍스트만 사용. O_PATH descriptor를 확보한 뒤 원래 경로를 새 파일로 replace. 기존 descriptor를 /proc/self/fd로 재open한 값은 old, 일반 pathname으로 다시 읽은 값은 new, inode도 서로 달랐다. 별도로 O_PATH|O_NOFOLLOW는 symlink target이 아니라 symlink 자체를 pin함을 fstat로 확인했다.

```python
import os,tempfile,pathlib,stat
with tempfile.TemporaryDirectory() as d:
    p=pathlib.Path(d)/'doc.txt';p.write_bytes(b'old')
    fd=os.open(p,os.O_PATH|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        before=os.fstat(fd)
        g=p.with_name('replacement');g.write_bytes(b'new');g.replace(p)
        with open(f'/proc/self/fd/{fd}','rb') as f:old=f.read()
        assert old==b'old' and p.read_bytes()==b'new'
        assert before.st_ino!=p.stat().st_ino
    finally:os.close(fd)
    p.unlink();p.symlink_to('replacement')
    fd=os.open(p,os.O_PATH|os.O_NOFOLLOW)
    try:assert stat.S_ISLNK(os.fstat(fd).st_mode)
    finally:os.close(fd)
```

두 실제 사례 통과. 기존 #442 모듈을 직접 실행하거나 실제 GUI/외부 앱을 실행한 실험은 아니다. 읽기 전에 descriptor를 pin하면 검증 과정에서 path의 변경과 inode를 구분할 수 있다. 하지만 마지막 검증 이후 외부 앱이 같은 이름으로 열면 다른 파일을 읽을 수 있다. 또한 열린 fd도 in-place 쓰기로부터 내용을 불변으로 만들지는 않는다. FD pinning을 snapshot, sandbox, 악성 문서 검사와 혼동하지 않는다.

## 공개 API 후보

- [open(2)](https://man7.org/linux/man-pages/man2/open.2.html), [openat2(2)](https://man7.org/linux/man-pages/man2/openat2.2.html): descriptor-relative path resolution 및 O_PATH semantics. parent symlink/race는 별도 제한.
- [Qt QDesktopServices](https://doc.qt.io/qt-6/qdesktopservices.html): URL 전달과 실제 앱 open 성공은 다르다.
- [XDG Desktop Portal OpenURI](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.OpenURI.html): OpenFile의 Unix fd 경로를 후보로 검토한다. Portal이 앱에 문서 접근을 넘기는 과정과 실제 backend 지원, grant와 원본 변경 semantics를 확인해야 한다. 해당 API를 사용한다고 원본이 immutable하거나 모든 앱이 같은 inode를 읽는다고 단정하지 않는다.

## 적용 gate

FILE-H01: 현 #442의 헤더 정책/경로 재검증 및 explicit open UX 보존. request generation/외부 앱 요청 accepted vs 실제 ready 구분.
FILE-H02: 사용자 선택 파일의 descriptor 기반 handoff가 지원되는 Portal 환경과 일반 pathname fallback을 비교. unsupported/denied/cancelled 및 grant lifetime, default handler 및 사용자 선택을 존중. AI에게 default open 자동 권한 부여 금지.
FILE-H03: 변경이 허용되지 않는 preview에는 bounded read-only copy 또는 검증된 immutable snapshot을 선택적으로 검토. 사용자 원본/메타데이터 변경 금지. 복사 비용, 임시 데이터 privacy 및 cleanup 검증.
FILE-H04: 동일 path replacement, parent rename/symlink, 동일 inode 변경, deleted-but-open, cancellation, wrong association, delayed launch, 외부 app failure. 실제 Qt 및 Portal 테스트는 별도.

#442의 현재 구현이 허용 경계를 명시하고 있으므로 독립 수정 대신 후속 verification으로 연결한다. #441의 atomic favorite storage와 #440의 search ranking도 별도 작업으로 진행 중이다.
