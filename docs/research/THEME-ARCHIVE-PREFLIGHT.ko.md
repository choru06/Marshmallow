# 공개 기술 연구 24 — Candy Store 선언형 테마 패키지 사전 검증

2026-12-04 · EXT-C01/02, REL-02 · [테마 계약](MALLOWKIT-THEME-CONTRACT.ko.md) · [배포 연구](RELEASE-RECOVERY-SUPPLY-CHAIN.ko.md)
실제 Python 3.13.5 zipfile in-memory ZIP 12개를 생성/열고 제한 검사했다. 패키지를 파일시스템에 추출하거나 실제 마시멜로에 설치하지 않았다. 사용자 데이터 미사용.

## 공개 설계와 기존 코드

[main SettingsSchema.js @4c5c224](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/SettingsSchema.js)는 exportProfile/importProfile, normalizeProfiles, lookOnly와 설정 schema/profile migration을 이미 제공한다. 기존 외형 전용 공유 계약을 유지한다. ZIP은 기존 profile과 선언형 자산을 전달하는 별도 컨테이너일 뿐이다.

- [Python zipfile](https://docs.python.org/3/library/zipfile.html)의 extraction 주의 및 자원 한계. archive 경로/파일명은 신뢰하지 않고 실제 추출 전에 전체 검증. 검사와 설치 사이 원본을 다시 열지 않고 검증된 동일 데이터/descriptor를 사용한다.
- [TUF 명세](https://theupdateframework.github.io/specification/latest/)는 root/timestamp/snapshot/targets 역할, 서명, version, expiry, length/hash 확인을 정의한다. SHA-256만으로 발행자 인증이나 rollback/freeze 보호가 되지 않는다. 실제 TUF client 도입 검토와 로컬 파일 검사 분리.
- [Flatpak 권한](https://docs.flatpak.org/en/latest/sandbox-permissions.html)은 향후 실행 확장에 대한 참고. 선언형 테마 v1에서 QML/JS/Python/실행 shader/외부 URI는 제외. 서명된 코드라고 shell 권한으로 자동 실행하지 않는다.

## 실제 ZIP 실험

일반 파일 mode 0644, 허용 파일당 4096B 및 총 8192B 제한, manifest SHA-256. 경로는 NFC+casefold 중복 검사용으로만 변환하고 실제 이름을 바꾸지 않는다. 합성 제한으로 실제 패키지 한도는 아직 결정하지 않았다.

| 입력 | 관측 |
| --- | --- |
| 정상 assets/a.txt | ok |
| ../a.txt | path |
| /a.txt | path |
| assets\\a.txt | path |
| C:/a.txt | path |
| symlink mode | mode |
| executable mode | mode |
| 압축 전 5000B | size |
| manifest와 내용 불일치 | hash |
| manifest에만 존재하는 파일 | missing |
| A.txt/a.txt | duplicate |
| é.txt / e+combining acute.txt | duplicate |

12/12 기대 판정 일치. casefold/NFC 중복은 플랫폼 간 이식성을 위한 보수 정책이며 Linux FS가 항상 동일한 이름으로 취급하는 것은 아니다.

```python
import zipfile,io,stat,hashlib,unicodedata
def pack(entries):
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for path,data,mode in entries:
            i=zipfile.ZipInfo(path);i.create_system=3
            i.external_attr=mode<<16;i.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(i,data)
    return b.getvalue()
def validate(raw,expected):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        seen=set();total=0
        for i in z.infolist():
            n=i.filename;parts=n.split('/')
            key=unicodedata.normalize('NFC',n).casefold()
            mode=i.external_attr>>16
            if '\\' in n or any(x in ('','.','..') for x in parts) or ':' in n:return 'path'
            if key in seen:return 'duplicate'
            seen.add(key)
            if stat.S_IFMT(mode)!=stat.S_IFREG or mode&0o111:return 'mode'
            if i.file_size>4096 or total+i.file_size>8192:return 'size'
            total+=i.file_size
            if n not in expected:return 'manifest'
            with z.open(i) as f:data=f.read(4097)
            if len(data)!=i.file_size or hashlib.sha256(data).hexdigest()!=expected[n]:return 'hash'
        return 'ok' if len(seen)==len(expected) else 'missing'
f=stat.S_IFREG|0o644;x=b'cream';h=hashlib.sha256(x).hexdigest()
cases=[
 ('valid',[('assets/a.txt',x,f)],{'assets/a.txt':h},'ok'),
 ('traversal',[('../a.txt',x,f)],{},'path'),
 ('absolute',[('/a.txt',x,f)],{},'path'),
 ('backslash',[('assets\\a.txt',x,f)],{},'path'),
 ('drive',[('C:/a.txt',x,f)],{},'path'),
 ('symlink',[('assets/a.txt',x,stat.S_IFLNK|0o777)],{},'mode'),
 ('executable',[('assets/a.txt',x,f|0o111)],{},'mode'),
 ('size',[('assets/a.txt',b'A'*5000,f)],{},'size'),
 ('hash',[('assets/a.txt',b'other',f)],{'assets/a.txt':h},'hash'),
 ('missing',[],{'assets/a.txt':h},'missing'),
 ('casefold',[('assets/A.txt',x,f),('assets/a.txt',x,f)],{'assets/A.txt':h,'assets/a.txt':h},'duplicate'),
 ('nfc',[('assets/é.txt',x,f),('assets/e\u0301.txt',x,f)],{'assets/é.txt':h,'assets/e\u0301.txt':h},'duplicate')]
for name,entries,m,w in cases:assert validate(pack(entries),m)==w
```

이 작은 fixture는 production ZIP validator가 아니다. archive 자체/central directory 길이, entry count, 원래 파일명 NUL 및 encoding, local header 차이, CRC 오류·암호화·압축 형식·특수 mode·파일/디렉터리 prefix 충돌, actual streaming bytes/CPU/time, manifest schema/duplicate keys, 모든 asset parser를 추가로 검증해야 한다. 단순 전체 read나 zipfile.extractall 사용을 제안하지 않는다.

## 구현 gate

EXT-Z01: manifest version/ID/schema/허용 타입/entry count/압축·비압축·decode budget 및 signature metadata 검증.
EXT-Z02: path traversal·symlink·prefix collision·NFC/casefold·손상 archive/duplicate manifest, bounded streaming 테스트. staging 전용 dirfd/OS 경계 및 no-clobber publish.
EXT-Z03: profile import는 기존 lookOnly 사용, 사용자 preview/승인, 접근성·작업 데이터·개인 파일·비밀 제외, 설치 실패 시 기존 설정 보존.
EXT-Z04: 검증된 TUF client와 release trust policy 별도 실험; local import와 signed store update 분리.
EXT-Z05: untrusted PNG/SVG/font/asset parser의 크기·시간·리소스 제한, 실행 확장은 별도 격리.

ZIP 12개를 실제로 생성하고 사전 판정했지만 실제 추출·설치·서명·sandbox는 미검증.
