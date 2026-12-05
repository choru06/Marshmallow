# 공개 기술 연구 39 — Candy Store 서명 확인과 원자적 게시

2026-12-04 · EXT-Z02/Z04, REL-02/03 · [ZIP 검증](THEME-ARCHIVE-PREFLIGHT.ko.md)
Linux 6.18.64, Python 3.13.5, cryptography의 Ed25519 및 실제 libc renameat2. 임시 ZIP 하나와 생성한 일회용 key, 임시 root에서만 실행. 실제 배포자 key나 TUF repository, 사용자 설치 경로는 사용하지 않았다.

## 실제 관측 5개

| 시험 | 결과 |
| --- | --- |
| 정상 ZIP Ed25519 signature | verify 성공 |
| 동일 signature + archive 뒤 byte 추가 | InvalidSignature |
| 검증된 파일의 staged directory publish | 정확한 bytes, staging 이름 제거 |
| 동일 버전 directory가 이미 존재 | EEXIST, 기존 directory 및 stage 보존 |
| destination이 symlink | EEXIST, symlink 및 stage 보존 |

[renameat2(2)](https://man7.org/linux/man-pages/man2/rename.2.html)의 RENAME_NOREPLACE는 기존 대상을 교체하지 않는다. 실제 filesystem의 지원이 필요하며 일반 rename/replace로 조용히 fallback하지 않는다. 같은 filesystem에서의 이름 게시와 전원 장애 내구성은 별개다.

## 재현 핵심

```python
import os,ctypes,tempfile,pathlib,zipfile,io,errno
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
lib=ctypes.CDLL(None,use_errno=True)
lib.renameat2.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
lib.renameat2.restype=ctypes.c_int
key=Ed25519PrivateKey.generate();pub=key.public_key();raw=io.BytesIO()
with zipfile.ZipFile(raw,'w') as z:z.writestr('palette.json',b'{"color":"#ffeecc"}')
archive=raw.getvalue();sig=key.sign(archive);pub.verify(sig,archive)
try:pub.verify(sig,archive+b'x');raise AssertionError
except InvalidSignature:pass
with tempfile.TemporaryDirectory() as d:
    p=pathlib.Path(d);root=os.open(p,os.O_DIRECTORY|os.O_RDONLY)
    def stage(name):
        os.mkdir(name,0o700,dir_fd=root)
        s=os.open(name,os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY,dir_fd=root)
        try:
            with zipfile.ZipFile(io.BytesIO(archive)) as z:
                assert z.namelist()==['palette.json']
                i=z.getinfo('palette.json');assert i.file_size<=4096
                data=z.read(i);assert len(data)==i.file_size
                f=os.open('palette.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=s)
                with os.fdopen(f,'wb') as out:out.write(data);out.flush();os.fsync(out.fileno())
            os.fsync(s)
        finally:os.close(s)
    def publish(src,dst):
        if lib.renameat2(root,src.encode(),root,dst.encode(),1)<0:
            e=ctypes.get_errno();raise OSError(e,os.strerror(e))
        os.fsync(root)
    try:
        stage('stage1');publish('stage1','theme-v1')
        assert not (p/'stage1').exists()
        assert (p/'theme-v1'/'palette.json').read_bytes()==b'{"color":"#ffeecc"}'
        stage('stage2')
        try:publish('stage2','theme-v1');raise AssertionError
        except OSError as e:assert e.errno==errno.EEXIST
        assert (p/'stage2'/'palette.json').exists()
        os.symlink('theme-v1',p/'alias')
        try:publish('stage2','alias');raise AssertionError
        except OSError as e:assert e.errno==errno.EEXIST
        assert (p/'alias').is_symlink() and (p/'stage2').exists()
    finally:os.close(root)
```

## 생산 계약

일회 생성 key로 signature의 원리를 검증했을 뿐 신뢰 배포 시스템을 완성하지 않았다. [TUF spec](https://theupdateframework.github.io/specification/latest/)의 trusted root, threshold, delegation, version/expiry, metadata 및 target length/hash, key rotation을 검증된 라이브러리에서 처리한다. archive signature 성공은 asset 안전성이나 사용자 승인과 동일하지 않다. 실제 ZIP 검증은 연구 24의 전체 path/schema/size/CRC/mode/duplicate 및 parser budget, signed metadata 검증 후 같은 bytes를 stage에 기록한다. 이 fixture는 고정 단일 파일만 허용하며 일반 archive extractor가 아니다. 실제 install root는 private owner/identity 및 경로 검증, descriptor-relative traversal, bounded streaming과 journal을 요구한다.

버전별 immutable directory 게시와 활성 profile 선택 pointer의 변경은 별도 transaction이다. 기존 version 교체 없이 신규 version을 publish하고 기존 SettingsSchema lookOnly profile 검증 및 사용자 승인 후 활성화. 실패하면 이전 설정을 유지. stage 정리는 해당 operation 소유임을 확인한 경로만 대상으로 한다. 실제 시스템의 power-loss, multi-process installer race, ENOSPC, fsync 오류, rollback, TUF client는 미검증.
