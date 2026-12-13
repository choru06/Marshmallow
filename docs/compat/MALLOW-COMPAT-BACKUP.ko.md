# Mallow Compat Phase 0.9 — 오프라인 Wine 환경 백업 및 새 환경 복원

## 사용법

모든 Wine 프로그램 및 관련 프로세스를 사용자가 완전히 종료하고 외부 Wine 도구도 사용하지 않을 때만 백업한다. --confirm-offline은 사용자 확인이며 실제 유휴/원자적 파일시스템 snapshot의 증거가 아니다. Wine 서버를 강제 종료하지 않는다.

    python3 -B -m apps.compat.backup create graphics graphics-before-update --confirm-offline
    python3 -B -m apps.compat.backup inspect graphics-before-update
    python3 -B -m apps.compat.backup verify graphics-before-update
    python3 -B -m apps.compat.backup restore graphics-before-update graphics-restored

기본 저장 위치: XDG_DATA_HOME/marshmallow-compat-backups (기본 ~/.local/share). 기존 관리 prefix만 지원. 명시적 Wine 엔진 연결 환경(#480)과 해당 표시 또는 sidecar가 남은 환경은 지원하지 않는다. 기존 이름에 복원하거나 덮어쓰지 않는다. 복원한 환경은 새 이름으로 등록하며 기존 catalog의 앱 등록 정보/레시피/엔진 연결은 복제하지 않는다. 시스템 Wine 버전 변경 및 실제 실행 가능성은 검증되지 않는다.

Wine의 dosdevices/c:, z: 및 사용자 폴더 링크는 실제 대상 데이터를 읽지 않고 링크 문자열로 보관한다. verify는 링크 개수 및 lexical 외부 링크 힌트 수를 보여 준다. inspect 명령은 객체의 실제 바이트를 읽지 않고 모든 링크의 경로와 대상 문자열을 명시적으로 표시한다. inspect 또는 manifest.json으로 실제 링크 문자열을 직접 검토한 뒤 모든 링크를 복원하는 데 동의하면 restore에 --allow-links를 추가한다. 외부 링크가 호스트 파일에 접근할 수 있으며 내부처럼 보이는 링크도 다른 링크를 통해 외부로 향할 수 있다. 링크는 모든 일반 파일 쓰기 이후 생성하며 대상은 읽거나 수정하지 않는다. 백업은 신뢰 가능한 사용자 데이터로만 사용하고 복원은 실행 승인이나 sandbox가 아니다.

## 저장 및 검증 계약

- 자체 디렉터리 bundle: manifest.json + objects/00000000.bin 등의 번호 객체. SHA-256 및 정확한 크기, 경로·종류·사용자 실행 비트, 링크 문자열을 보관. 외부 archive를 해제하지 않는다. root와 bundle/object 폴더는 0700, 객체 및 manifest 0600. 파일은 사용자 읽기/쓰기 및 기존 사용자 실행 비트만 복원, 디렉터리는 0700. ACL, xattr, 소유권 변경, 원래 전체 권한, 타임스탬프, sparse hole 및 hardlink 관계는 보존하지 않는다. 하드링크/특수 파일/다른 uid/다른 장치 항목을 만나면 중단한다. 같은 장치의 bind mount까지 식별하지 못한다.
- 최대 50,000 항목, 깊이 32, manifest 16MiB, 파일당 16GiB, 총 64GiB, 256KiB streaming buffer. 전체 디렉터리 목록과 manifest는 제한된 메모리 사용이 필요하다. 압축/중복 제거/파일시스템 스냅샷 없음. 디스크 여유 공간은 OS 오류로 처리하며 별도 공간 예약 없음.
- 원본 prefix exclusive nonblocking flock(협력 호출만), fd-relative O_NOFOLLOW 및 읽기 전후 파일 identity 비교, 전체 트리 재검사. 동시 변경 감지 시 폐기. 외부 앱/분리된 Wine 프로세스 및 같은 uid의 수동 변경과 완전한 상호 배제 불가. 파일별 안정적인 읽기와 2회 메타데이터 검사이며 일관된 시점의 snapshot을 보장하지 않는다.
- 백업 및 복원 모두 숨김 staging 디렉터리에 기록 후 fsync, Linux renameat2(RENAME_NOREPLACE)로 새 이름에 원자적 게시. 지원하지 않는 파일시스템에서는 실패하며 덮어쓰기 fallback 없음. 게시 전 실패 시 자체 staging만 정리, 강제 프로세스 종료/전원 손실/정리 오류는 숨김 staging이 남을 수 있다. rename 후 fsync 실패 시 게시 여부를 직접 확인한다. 기존 파일/환경은 수정하지 않는다.
- 복원은 엄격한 manifest JSON 중복 키·경로 검증, 알려진 부모 폴더만 사용, 객체 집합 및 크기/해시/권한 확인, 원본 백업 폴더와 manifest/objects identity의 마지막 재확인까지 완료한 후 새 폴더를 게시. 링크는 마지막에 생성. 해시 일치가 출처나 서명 신뢰를 증명하지 않는다. 백업 데이터가 외부에서 동시에 수정되지 않도록 사용자 책임하에 보관한다. 별도 데몬/polling/자동 백업/자동 설치/강제 종료 없음.

## 검증

임시 prefix 및 실제 파일시스템/locks/atomic rename을 이용한 테스트. 실제 Wine 레지스트리 및 DXVK/VKD3D 설치 전후 복원, 앱의 정상 구동, 디스크 장애/전원 중단 및 실제 GPU·전력 측정은 후속 검증. 그래픽 설치 트랜잭션(#487)과 엔진 고정 환경 백업은 별도 계약/테스트가 필요하다.
