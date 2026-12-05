# 공개 기술 연구 07 — 파일 작업·문서 저장·백업의 트랜잭션

2026-12-04 · FILE-T01 / KIT-01 / REC-01 · [전략](../OS-TECHNOLOGY-STRATEGY.ko.md)
범위: #16 notes_store.py 정적 검토, 공개 파일 API 및 SQLite 명세, 임시 파일·DB 직접 실험. 사용자 파일 및 실제 앱 변경 없음.

## 1. 현재 코드에서 출발

[#16 notes_store.py @cc714d4](https://github.com/choru06/Marshmallow/blob/cc714d48fba7597ed64ef7d90277acd60367c8e6/apps/native/notes_store.py)는 문서 수 2000, 제목 120, 본문 65536 문자 상한, private path 검증, SQLite transaction, schema version 및 revision CAS를 갖춘다. 저장 시 WHERE id=? AND revision=? AND trashed=0으로 충돌을 감지한다. 휴지통도 revision을 검증한다. 현재 소스에서 WAL 모드 강제 설정은 확인되지 않는다. 아래 WAL 실험은 미래 동시 접근/백업 기능 연구이지 현재 결함 재현이 아니다.

| 참고 기술 | 적용과 경계 |
| --- | --- |
| [GIO File](https://docs.gtk.org/gio/iface.File.html) | 비동기 copy/move/trash/monitor, progress 및 cancel; native move가 없으면 copy+delete fallback이 가능하므로 원자적 이동이라고 단정하지 않음 |
| [Qt QSaveFile](https://doc.qt.io/qt-6/qsavefile.html) | 임시 파일 후 commit; 내부 설정은 directWriteFallback 기본 비활성 유지. 사용자 문서의 fallback도 원본 보호 정책 없이 허용 금지 |
| [Trash Specification](https://specifications.freedesktop.org/trash/latest/) | home trash 및 filesystem별 trash, .trashinfo의 path/deletion date, 파일과 metadata 일관성; 다른 mount에서 home으로 강제 이동 금지 |
| [openat2](https://man7.org/linux/man-pages/man2/openat2.2.html) / [kernel pathname lookup](https://docs.kernel.org/filesystems/path-lookup.html) | dirfd 기준 RESOLVE_BENEATH/NO_MAGICLINKS/NO_SYMLINKS; 지원 여부 확인, 파일 이름 문자열 prefix만으로 안전성 판정 금지 |
| [SQLite Online Backup](https://www.sqlite.org/backup.html) | 일관된 DB 복사; raw DB 파일 복사와 다름 |
| [Document Portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.Documents.html) | 선택 문서 접근 권한, app별 grant; 파일 작업 UI와 AI 권한을 별도 관리 |

## 2. 직접 실행한 WAL 백업 실험

Linux 임시 디렉터리, Python sqlite3 3.46.1. 새 DB에서 WAL과 autocheckpoint 비활성화, 첫 문서 커밋 후 명시 checkpoint, 두 번째 문서 커밋 후 연결이 열린 상태에서 main DB만 복사하거나 backup API로 복사했다.

```python
import sqlite3, pathlib, tempfile, shutil
with tempfile.TemporaryDirectory() as d:
    p=pathlib.Path(d); src=p/"source.db"
    c=sqlite3.connect(src)
    c.execute("pragma journal_mode=WAL")
    c.execute("pragma wal_autocheckpoint=0")
    c.execute("create table notes(id integer primary key,body text)")
    c.execute("insert into notes values(1,?)",("first",)); c.commit()
    c.execute("pragma wal_checkpoint(TRUNCATE)")
    c.execute("insert into notes values(2,?)",("second",)); c.commit()
    shutil.copyfile(src,p/"main-only.db")
    b=sqlite3.connect(p/"backup.db"); c.backup(b)
    m=sqlite3.connect(p/"main-only.db")
    for db in (c,m,b):
        print(db.execute("select count(*) from notes").fetchone())
    print(b.execute("pragma integrity_check").fetchone())
    m.close(); b.close(); c.close()
```

| 대상 | 실제 문서 수 |
| --- | ---: |
| 열린 원본 | 2 |
| main DB 파일만 복사 | 1 |
| SQLite backup API | 2 |
| backup integrity_check | ok |

원본 WAL 크기 4152 bytes 관측. 이 한 fixture는 crash durability나 모든 SQLite journal mode를 증명하지 않는다. 향후 문서 백업은 app 소유의 backup/export API를 사용하고 temp→검증→사용자 선택 경로 publish로 처리한다. WAL 포함 파일을 무조건 복사하는 방식도 동시 쓰기 중 일관성을 자동 보장하지 않는다.

## 3. 파일 작업 상태 계약

Mallow File의 초기 MVP는 기존 GIO/Qt를 평가하며 remote URI/symlink 정책과 취소 계약을 명시한다. 파일 삭제·이동·복사는 Native Intent MVP보다 먼저 일반 사용자 UI에서 안전하게 구현한다.

| 상태 | 책임 |
| --- | --- |
| planned | 읽기 전용 source identity, destination, collision, bytes/unknown, 권한 및 mount 확인 |
| authorized | 사용자가 대상·덮어쓰기·충돌 정책을 승인, 경로가 바뀌면 재확인 |
| staging | destination과 같은 filesystem에 배타적 temp, chunked copy, 진행 및 취소 |
| verified | source 변경/short write/metadata 및 필요시 hash 검사; 원본 유지 |
| published | overwrite 없는 원자적 publish 가능 여부 확인; 기존 이름과 충돌 시 사용자 결정 |
| source cleanup | move인 경우 destination publish 확인 뒤 원본 identity를 다시 검증. cross-filesystem에서 실패 시 원본/복사본 둘 다 보존 |
| completed / partial / cancelled / unknown | 각 항목의 최종 상태를 구분. timeout에 전체 작업 자동 재실행 금지 |

같은 파일시스템의 rename과 cross-filesystem copy/delete는 다른 작업이다. 되돌리기는 원래 경로·현재 identity·사용자 변경 여부를 다시 확인하고, 복구 가능하지 않은 경우 명시한다. remote/backend의 rename, cancellation, fsync 보장은 별도 capability다. 삭제를 휴지통 실패의 자동 fallback으로 삼지 않는다. ACL/xattr/권한/mtime/희소 파일/심볼릭 링크는 보존 범위를 명시하고 unsupported를 기록한다.

실제 임시 dirfd 테스트에서 마지막 경로 요소가 외부 파일을 가리키는 symlink일 때 os.open(..., O_NOFOLLOW, dir_fd=...)는 ELOOP(40)를 반환했다. 이는 마지막 구성 요소 검사일 뿐 상위 경로의 symlink와 rename race를 막지 못한다. 전체 경로 정책은 openat2 또는 적절한 descriptor-relative walker 및 기존 플랫폼 기능에 의존하고, unsupported이면 위험한 경로의 쓰기를 중단한다.

## 4. 메모·문서 공통 저장 모델

- app이 단일 저장 주체, revision CAS와 충돌 초안 보존을 유지. UI의 미저장 표시/실패 오류/재시도는 DB commit 결과와 연결.
- 마이그레이션은 새 schema를 이해하는 앱에서 transactional 적용, 이전 DB backup/복구 경로를 마련. 구버전 앱으로 rollback하면 읽기/쓰기 가능 여부를 따로 판단.
- private XDG 경로 및 sidecar 권한, 백업에서 사용자 선택 파일만 외부 제공. 검색/AI는 저장 DB 파일 직접 읽기 대신 제한된 app API.
- 삭제/휴지통 복원/충돌 원본/자동 저장 상태를 구분. 메모 내용과 전체 경로를 시스템 진단 로그에서 제외.

## 5. 구현 티켓

FILE-T01: GIO/Qt native vs fallback adapter PoC 및 cancellation 실측.
FILE-T02: 같은 이름·동일 파일·symlink·external mount·디스크 부족·원본 변경·강제 종료 테스트.
FILE-T03: trash/restore collision, percent-encoded path, 다른 filesystem, 취소·복구.
FILE-T04: notes backup/export API와 schema migration, 동시 writer/CAS, WAL과 rollback journal 백업 검증.
FILE-T05: file operation progress를 아일랜드/알림과 연결하되 앱 상태 조회만 공유; AI는 preview 및 별도 승인 이후.

실제 수행: WAL fixture와 마지막 경로 요소 symlink 거부 실험. GIO/Qt, 여러 filesystem, 앱 UI 및 전원 장애 실험은 미실행.
