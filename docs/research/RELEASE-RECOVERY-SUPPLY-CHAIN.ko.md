# 공개 기술 연구 05 — 배포·재현성·업데이트·복구

2026-12-04 · REC-01 / EXT-01 · [전략](../OS-TECHNOLOGY-STRATEGY.ko.md)
범위: 기존 설치 계약, 공개 배포/보안 명세 조사, 작은 ZIP 재현성 실험. 실제 시스템 설치·업데이트·서명·배포는 미실행.

## 1. 현재 계약을 유지한다

[UPDATES.ko.md @4c5c224](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/docs/UPDATES.ko.md)는 동일 0.1.0 베타 교체, 읽기 전용 status/preview, 변경된 사용자 옵션 파일 보존, 임시 위치 검증 후 교체, 중단 전 상태 복구, 완료 후 정리, 실행 중 셸 보호를 설명한다. 다른 버전 번호 마이그레이션은 미지원. 기존 `touch_session.py`와 `tests/test_touch_update.py`를 교체하지 않고 단계별로 확장한다.

| 공개 기술 | 연구 결론 |
| --- | --- |
| [Reproducible Builds SOURCE_DATE_EPOCH](https://reproducible-builds.org/specs/source-date-epoch/) | 빌드 시각을 소스 기반의 고정 시각으로 대체; 압축/파일 순서/모드/툴체인 역시 고정 |
| [Flatpak manifests](https://docs.flatpak.org/en/latest/manifests.html) 및 [dependencies](https://docs.flatpak.org/en/latest/dependencies.html) | 앱 runtime/manifest와 제한된 권한 및 명시적 extension point; 셸 전체를 무리하게 sandbox 앱으로 대체하지 않음 |
| [TUF security](https://theupdateframework.io/docs/security/) | 잘못된 파일·다운그레이드·freeze·mix-and-match·키 유출에 대비하는 서명 메타데이터 및 만료/권한 분리 |
| [systemd.service](https://www.freedesktop.org/software/systemd/man/257/systemd.service.html) | 서비스 restart와 rate limit, watchdog; 저장 데이터 원복과는 별개 |
| [Fedora Kinoite 업데이트 문서](https://docs.fedoraproject.org/en-US/fedora-kinoite/updates-upgrades-rollbacks/) | 원자적 배포판 업데이트 연구 후보. 해당 원문은 이번 조회에서 접근 거부되어 세부 절차·현재 구현 검증은 보류 |

기존 OS를 바꾸지 않고도 앱/셸 패키지 배포와 복구는 가능하다. 자체 OS deployment와 사용자 앱/테마 패키지 및 사용자 문서 백업의 책임을 분리한다. 후보 Linux 배포판의 실제 최신 이미지와 롤백 의미를 검증하기 전 특정 기반 OS로 확정하지 않는다.

## 2. 실제 실험: ZIP 재현성

Python 표준 zipfile, 메모리, ZIP_STORED, 합성 파일 두 개(내용 동일). 순서와 시각만 바꿔 두 번 빌드하고, 정렬·시각·파일 권한·creator metadata를 정규화한 두 번 빌드를 비교했다.

```python
import io,zipfile,hashlib,stat
files={"manifest.json":b'{"schema":1,"id":"demo"}\n',
       "assets/card.txt":b"cream\n"}
def pack(entries, stamp, deterministic):
    b=io.BytesIO()
    with zipfile.ZipFile(b,"w") as z:
        for name in sorted(entries) if deterministic else entries:
            info=zipfile.ZipInfo(name,(2026,12,4,0,0,0) if deterministic else stamp)
            info.create_system=3
            info.external_attr=(stat.S_IFREG|0o644)<<16
            info.compress_type=zipfile.ZIP_STORED
            z.writestr(info,entries[name])
    return b.getvalue()
rev=dict(reversed(list(files.items())))
for det in (False,True):
    a=pack(files,(2026,12,4,1,0,0),det)
    b=pack(rev,(2026,12,4,2,0,0),det)
    print(det,len(a),hashlib.sha256(a).hexdigest(),
          hashlib.sha256(b).hexdigest(),a==b)
```

| 모델 | SHA-256 A 앞 12자리 | SHA-256 B 앞 12자리 | byte 동일 |
| --- | --- | --- | --- |
| 순서·timestamp 미정규화 | 2ef597df0aed | d331c306a406 | N |
| 정규화 | d13ece20913c | d13ece20913c | Y |

둘 다 261 bytes. 정규화 모델의 전체 SHA-256: `d13ece20913ca64858f19fbcad6add1baed8d5d8e8f148a7372710de70d151d9`. 이는 두 개 합성 파일의 결과이며 실제 마시멜로 릴리스 재현성을 증명하지 않는다. 실전에서는 SOURCE_DATE_EPOCH UTC를 ZIP의 DOS timestamp 범위/2초 해상도에 맞게 변환하고, 파일별 의도된 실행 권한 보존, 동일 경로 정렬, UTF-8 및 정규화 충돌 거부, 배포 형식/압축기 버전 고정, 빌드 경로·생성물의 비결정적 시각 제거가 필요하다. 모든 파일을 0644로 강제하면 start.sh 등 실행 권한을 훼손한다.

## 3. 배포 단계와 trust

- Phase A: 기존 per-user 설치와 동일 버전 업데이트를 유지하고, git revision 및 artifact hash, 정확한 포함 경로와 mode, 도구 버전, 원본 LICENSE/THIRD_PARTY, 생성물 검사 결과를 release manifest에 기록.
- Phase B: MallowKit 앱별 배포. Flatpak/RPM/DEB 후보는 실제 배포판별 앱 테스트를 거쳐 선정. portal 권한, 앱 저장소, host service 접근 범위를 검증. 셸/login session은 OS 통합 패키지로 별도 관리.
- Phase C: 다중 버전 staging + 사용자 명시적 선택/복원. 새 버전과 구 버전의 설정 schema/read/write 호환 행렬, 마이그레이션 전 원본 snapshot, 설치 기록의 transaction journal, 데이터 실패 시 안전한 중단. 이전 package가 새 schema를 읽지 못하면 단순 binary rollback만으로 충분하지 않다.
- Phase D: 자체 OS image는 별도 실험. 설치 장치 선택, 데이터 백업, secure boot 지원 여부, 업데이트 실패와 복구, 장치 드라이버 검증이 선행 조건.

TUF에 관해: hash만으로 발행자 신원을 확인할 수 없고, 서명이 유효해도 오래된 메타데이터일 수 있다. 장기 배포에는 검증된 TUF 구현 등 실제 update framework를 채택하는 방향을 우선한다. 임의 암호 프로토콜을 직접 구현하지 않는다. 네트워크로 신규 업데이트를 자동 탐색/다운로드/설치하는 것은 이 문서 범위 밖이다. 의도적인 로컬 롤백은 사용자에게 위험을 알리고 허용 정책을 적용하되, 서버가 예전 버전을 제공하는 공격과 구분한다.

## 4. 복구 상태 및 장애 주입 계약

| 상태 | 복구 결과 |
| --- | --- |
| preview | 아무 것도 기록/교체하지 않음 |
| staged | 내용/mode/서명/호환성 검사; 실패 시 임시본만 정리 |
| prepared | 복구 journal과 이전 정상 정보가 준비됨 |
| switched | 실행 파일/선택 포인터 변경; 사용자가 원본 수정 시 무조건 덮어쓰지 않음 |
| health-check | 새 세션의 필수 기능 확인, 실패하면 명시된 복구 경로 |
| committed | 완료된 설치 기록 보존, 임시본 정리 |
| quarantined | 불확실한 원본/설치 상태를 보존하고 안전 모드/수동 확인 |

실제 파일 교체 원자성은 파일 시스템/동일 mount, fsync, rename semantics 및 기존 journal 구현을 확인해야 한다. 상태 이름은 proposal이지 현재 코드의 정확한 enum이 아니다. 프로그램이 종료되어도 완료/미완료를 다시 판별해야 하며, 사용자가 수정한 파일과 앱 데이터에 대한 파괴적 rollback은 금지한다.

## 5. 수용 실험

| ID | 작업 | 증거 |
| --- | --- | --- |
| REL-01 | 실제 배포물 재현성 | 동일 고정 commit/툴체인의 서로 다른 작업 경로·시간 두 빌드, sha256 및 file/mode manifest 비교 |
| REL-02 | manifest와 package 안전성 | 중복 경로, path traversal, symlink, 허용 타입, 과대 압축, 무결성 오류를 변경 전에 거부 |
| REL-03 | 설치/갱신/복구 | 기존 tests/test_touch_update.py 회귀, staging/rename/journal 각 경계 SIGTERM·강제 종료, 개인 파일 보존 |
| REL-04 | schema upgrade/rollback | 0.1.0에서 신규 버전, 읽기 호환 불가 시 백업/복구 명확, 다운그레이드 무조건 적용 금지 |
| REL-05 | 배포 채널 | signed metadata/expiry/취소/잘못된 의존성, 안전한 trust rotation 테스트 |
| REL-06 | 독립 session 설치 | 실제 배포판·GPU·입력기·portal·잠금·로그아웃 및 uninstall |

직접 실행한 것은 ZIP 산술/바이트 재현성 fixture뿐이다. 실제 release 빌드, 설치/롤백, 서명, systemd 및 Fedora 이미지 동작은 미검증이다.
