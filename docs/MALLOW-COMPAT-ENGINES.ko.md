# Mallow Compat Phase 0.7 — Wine 엔진 연결

이미 설치한 신뢰할 수 있는 Wine 배포본의 bin 폴더를 새 관리 환경에 명시적으로 연결한다. 서로 다른 버전으로 만든 prefix를 자동 변경하거나 이동하지 않는다.

    python3 -B -m apps.compat prefix create graphics
    python3 -B -m apps.compat prefix bind graphics /opt/wine-example/bin
    python3 -B -m apps.compat prefix engine graphics
    python3 -B -m apps.compat prefix plan-init graphics
    python3 -B -m apps.compat prefix init graphics
    python3 -B -m apps.compat prefix detail graphics

detail의 path를 기존 catalog add/plan/run의 --prefix에 전달한다. prefix wait도 같은 번들의 wineserver --wait를 호출한다. 연결 없는 기존 prefix는 시스템 PATH 방식 유지. 앱별 레시피는 선택된 실행 계획에 추가된다. 엔진 선택은 앱별 임의 변경 대신 prefix별 1회 연결이다. 엔진 바이너리는 여러 prefix가 재사용할 수 있다.

## 검증 및 제한

- wine, wineboot, wineserver 세 entrypoint를 같은 bin 폴더에서 확인. root 또는 현재 uid 소유, 공유 쓰기 및 setuid/setgid 실행 파일 거부, 실행 권한 확인. 같은 폴더 내 symlink 허용(호출 이름 유지), 외부로 향하는 symlink는 거부. 일반적인 독립 설치 번들만 지원하며 배포판의 분산 경로/alternatives 및 Proton 전용 런처는 이 연결 기능의 지원 대상이 아님.
- 초기화·실행·대기에 고정 argv, WINELOADER, WINESERVER, child PATH 앞에 번들 bin을 사용. 기존 Wine 환경 변수 정리 유지. 부모 환경은 수정하지 않는다. 외부 wrapper의 내부 동작, 공유 라이브러리, 전체 배포본, 실제 서버 protocol/ABI 및 버전 일치까지 증명하지 않는다. version은 조회하지 않으며 현재 엔진 정보는 entrypoint identity만 확인한다.
- 빈 관리 prefix에서만 연결, 협력 실행/초기화와 exclusive flock, prefix 바깥 관리 root의 .engine-NAME.json(0600)을 no-overwrite publish/fsync. 기존 prefix 안에 파일을 쓰지 않는다. 저장된 prefix 및 3개 엔진 파일과 bin 폴더의 identity를 다시 확인. 엔진 파일 변경 시 자동 fallback/교체하지 않는다. 연결된 엔진의 업그레이드/재연결/삭제/백업은 미구현. 기존 데이터를 보존하고 새 이름의 환경을 만들 것을 권장한다.
- 기록 손상·교체·권한 변경 시 거부. 계획 후 기록/파일/선택 변경 시 재검증. 외부에서 sidecar를 삭제하면 이미 만든 계획은 거부되지만 새 계획은 연결 없는 기존 방식으로 돌아갈 수 있다. 동일 uid 공격이나 수동 메타데이터 삭제까지 막는 보안 경계가 아니다. 향후 복구/마이그레이션 계약에서 다룬다.
- 실제 Wine 설치/다운로드, 버전 다운로드·업데이트, Proton 실행, 강제 종료, daemon/polling 및 시스템 정책 변경 없음. Wine 자체의 정상 초기화/외부 라이브러리 동작은 차단하지 않는다. 실제 번들 및 GPU/IME/전력 검증 필요.

공개 환경 변수 계약: https://manpages.ubuntu.com/manpages/noble/man1/wine-stable.1.html
