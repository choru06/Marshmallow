# 공개 기술 연구 43 — 실제 Mallow Compat 계획과 실행 대상 identity

2026-12-04 · COMPAT-T01/T02 · [연구 42](MALLOW-COMPAT-PHASE0-REVIEW.ko.md)
#18 최신 head [ab34848](https://github.com/choru06/Marshmallow/tree/ab34848abdc0ee43c8dc9da63713d2aba33fb4d1). Linux 6.18.64, Python 3.13.5. connector로 조회한 apps/compat/core.py를 임시 디렉터리에 재현한 뒤 git hash-object=bd5e1286110cd0ab8086a08067f6e8245c540047 (8657 bytes) 일치 확인. 원본 모듈로 추가 독립 assertion 12개를 실행했다. 전체 원본 unittest suite의 로컬 실행은 이번에 하지 않았다. GitHub [compatibility-contract 최신 job](https://github.com/choru06/Marshmallow/actions/runs/47302341341/job/144936744833)의 로그에서 19개 테스트 성공을 별도로 확인했다.

| 실제 독립 시험 | 관측 |
| --- | --- |
| 한글/세미콜론 포함 EXE 경로 | 하나의 literal argv |
| 같은 경로에 다른 임시 파일을 원자적으로 교체 | inode 및 SHA-256 변경 |
| 교체 이후 같은 인수로 replan | 이전 Plan과 동일 |
| 교체 이전 Plan을 mock runner로 전달 | argv 그대로 전달, shell=False, mock exit 7 |
| Wine prefix 0755 | 허용 |
| Wine prefix 0775 | 거부 |
| Wine prefix symlink | 거부 |
| Steam uint32 최대 ID | 허용 |
| 최대+1 ID | 거부 |
| Flatpak option처럼 보이는 ID | 거부 |
| 12-byte ELF/AI marker fixture, 실행 bit | 계획 허용 |
| 같은 파일 실행 bit 제거 | 거부 |

12/12 기대 판정. 실제 Wine/Steam/Flatpak/AppImage 실행 및 설치 없음. 실행 함수는 mock만 사용했고 파일은 전부 임시 합성 데이터. 12-byte fixture는 실행 가능한 AppImage가 아니며 planner가 형식 힌트만 검사한다는 근거. 0755 허용은 비공유 쓰기 조건과 비밀 유지의 차이이며 기존 Phase 0 문서와 일치한다.

## 재현 핵심 (고정 checkout에서)

```python
from apps.compat import core
from unittest.mock import patch
from pathlib import Path
import tempfile,hashlib
def deny(fn):
    try:fn()
    except core.CompatError:return
    raise AssertionError
lookup=lambda name:'/usr/bin/'+name
with tempfile.TemporaryDirectory() as d:
    p=Path(d);f=p/'한글 ; literal.exe';f.write_bytes(b'first')
    prefix=p/'prefix';prefix.mkdir(mode=0o700)
    plan=core.make_plan('auto',str(f),str(prefix),lookup)
    assert plan.argv==('/usr/bin/wine',str(f))
    old=f.stat().st_ino;digest=hashlib.sha256(f.read_bytes()).hexdigest()
    g=p/'new';g.write_bytes(b'second');g.replace(f)
    assert f.stat().st_ino!=old and hashlib.sha256(f.read_bytes()).hexdigest()!=digest
    assert core.make_plan('auto',str(f),str(prefix),lookup)==plan
    with patch('apps.compat.core.os.geteuid',return_value=1000),patch('apps.compat.core.subprocess.run') as run:
        run.return_value.returncode=7
        assert core.execute(plan)==7 and run.call_args.args[0]==plan.argv and run.call_args.kwargs['shell'] is False
    prefix.chmod(0o755);assert core.make_plan('wine',str(f),str(prefix),lookup)==plan
    prefix.chmod(0o775);deny(lambda:core.make_plan('wine',str(f),str(prefix),lookup))
    prefix.chmod(0o700);link=p/'link';link.symlink_to(prefix)
    deny(lambda:core.make_plan('wine',str(f),str(link),lookup))
    assert core.make_plan('steam','4294967295',lookup=lookup).argv[-1]=='4294967295'
    deny(lambda:core.make_plan('steam','4294967296',lookup=lookup))
    deny(lambda:core.make_plan('flatpak','--help',lookup=lookup))
    a=p/'x.AppImage';a.write_bytes(b'\x7fELF'+b'\0'*4+b'AI\x02\0');a.chmod(0o700)
    assert core.make_plan('appimage',str(a),lookup=lookup).argv==(str(a),)
    a.chmod(0o600);deny(lambda:core.make_plan('appimage',str(a),lookup=lookup))
```

## 적용 계약

UI에서 사용자에게 preview한 plan과 실제 실행 시 file/prefix/engine identity를 연결해야 한다. 현재 Plan은 경로와 argv를 담으므로 동일 경로에 교체된 파일을 구별하지 못함을 실제로 확인했다. 이것을 검증되지 않은 보안 취약점으로 단정하지 않는다. Phase 0 CLI의 명시적 run은 다시 계획하며 UI 승인/저장된 plan 실행은 아직 미구현이다. 이후 planner/launcher에서 다음 gate를 도입한다.

- trusted location, 사용자 승인 시점의 identity 및 필요한 경우 bounded hash, operation/engine/version과 exact ref를 기록. 실행 전 변경 발견 시 새 preview/승인. stat/hash 비교 후 실행 사이 race는 남으므로 보안 강제 경계로 주장하지 않는다. [openat2(2)](https://man7.org/linux/man-pages/man2/openat2.2.html)와 descriptor-relative 접근을 검토하되 외부 엔진의 파일 재open 계약을 고려.
- 설치 여부와 실행은 별개; EXE 역시 installer일 수 있음. 환경 profile allowlist 및 prefix의 읽기 권한 정책, 사용자 데이터와 실행 환경 분리.
- engine 발견/계획 성공/프로세스 반환/실제 창 준비/앱 기능 정상의 다섯 증거를 구분. 동일 runtime 재시도·fallback을 자동 실행하지 않음.
- COMPAT-ID01: 위 fixture 및 engine/prefix 교체, trusted path, UI confirmation generation. COMPAT-ID02: 실제 앱 catalog ref와 platform/architecture/version. COMPAT-ID03: 실제 런타임/GUI/권한/IME/GPU 검증.

원본 생산 코드는 변경하지 않았다.
