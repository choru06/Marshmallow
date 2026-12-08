# Mallow Compat Phase 0.4 — Wine 전용 실행 환경 관리

2026-12-07 · main 366e7d9 기반 후속 개발. #18은 이미 main에 통합됨.

## 사용자 흐름

    python3 -B -m apps.compat prefix list
    python3 -B -m apps.compat prefix create graphics
    python3 -B -m apps.compat prefix detail graphics
    python3 -B -m apps.compat prefix plan-init graphics
    python3 -B -m apps.compat prefix init graphics
    python3 -B -m apps.compat prefix wait graphics --seconds 4

create는 빈 0700 디렉터리만 만들며 Wine이 없어도 가능하다. detail의 path를 기존 plan/run 및 catalog add의 --prefix에 전달한다. plan-init은 읽기 전용으로 wineboot --init과 WINEPREFIX를 보여 준다. init만 사용자 권한으로 실제 초기화를 요청한다. 기존 앱 등록과 외부 Wine prefix를 변경하거나 이전하지 않는다.

Wine의 시스템 기본 ABI를 사용하며 관리 환경의 초기화·일반 실행·자연 종료 대기에서 상속된 WINEARCH/WINELOADER/WINESERVER/WINEDLLPATH/WINEDLLOVERRIDES를 제거한다. 설치된 Wine이 초기 설정 중 네트워크, 추가 구성 요소 또는 대화 상자를 요구할 수 있다. 마시멜로가 독자적으로 런타임을 내려받지 않는다. wineboot 반환 코드와 파일 구조를 별도로 표시한다. Wine 자체의 준비 완료 또는 실제 프로그램 호환성을 의미하지 않는다.

## 보존 및 수명 계약

- XDG_DATA_HOME/marshmallow-compat-prefixes (기본 ~/.local/share) 아래 명시적 이름별 관리. 관리 root와 각 환경은 0700 및 현재 uid 소유. 일반 사용자만 create/init 가능. 이름은 ASCII slug 최대 64자, 최대 4096개 항목 조회. root 부재 시 list는 빈 결과, 파일 생성 없음.
- 열린 디렉터리 descriptor 기반 O_NOFOLLOW, 소유자와 모드 검증, 경로 교체 감지. 기존 이름의 파일/폴더를 덮어쓰거나 chmod하지 않는다. 정상 사용자 경로에 대한 방어이며 동일 uid의 공격/외부 engine 재open까지 방어하지 않는다.
- empty, layout-present, partial-or-unknown의 세 가지 구조 상태만 표시. drive_c 및 두 registry 파일 존재/형식/소유자 확인은 가벼운 힌트다. running, idle, ready 판단이 아니다. 내부 전체 트리 순회, 백그라운드 scan, daemon 및 timer 없음.
- 초기화는 빈 관리 환경에서만 가능하며 cooperating Mallow Compat 호출의 디렉터리 exclusive flock으로 동시 초기화를 거부한다. 기존 core.execute의 관리 환경 Wine 호출은 shared flock을 획득하고 layout-present 확인 후 실행한다. 빈/부분 관리 환경은 일반 실행으로 묵시 초기화하지 않으며 관리 환경의 하위 폴더도 별도 prefix로 실행하지 않는다. 외부 prefix의 기존 실행 경로와 환경 변수 상속은 유지. 관리 환경의 실행은 초기화 및 대기와 같은 기본 Wine 환경 변수 정책을 적용하며 임의 상속 DLL/loader/server override를 지원하지 않는다. Phase 0.6의 명시적 [앱 레시피](MALLOW-COMPAT-RECIPES.ko.md)는 허용된 DLL load order와 진단/그래픽 옵션만 child env에 적용한다. 잠금은 호출한 프로세스가 반환할 때까지이며 분리된 모든 Wine 프로세스나 외부 도구와의 완전한 상호 배제는 아님. 시작 실패, 취소, 부분 생성 이후 자동 재실행/정리/강제 종료하지 않는다. 부분 데이터는 보존하고 새 이름의 환경 또는 별도 사용자 검토를 안내한다.
- Wine prefix는 앱 설정 분리이지 보안 sandbox가 아니다. Wine의 호스트 파일 접근 및 기존 Z: 매핑 제한을 보장하지 않는다. 자동 초기화, 자동 업데이트, 강제 wineserver 종료, 시스템 전원 설정 변경 없음.

## 자연 종료 대기 (Phase 0.5)

prefix wait는 초기화/일반 실행과 같은 exclusive flock을 잡아 협력 호출이 진행 중이면 managed-invocation-active로 즉시 반환한다. 구조가 확인된 관리 환경에서만 시스템 wineserver --wait를 WINEPREFIX로 지정하여 1~30초 명시적 대기한다. timeout 시 생성한 대기 helper만 종료하며 기존 wineserver나 앱을 kill하지 않는다. 파일/엔진 identity 재검증. 반환 0은 upstream 대기 명령 반환 사실만 의미하고 safe_to_backup은 항상 false. 다른 Wine 버전/loader, 외부 실행 및 새로운 writer를 배제하지 않는다. 시스템 기본 Wine으로 만든 관리 환경을 대상으로 하며 실제 다른 버전의 서버와 호환 확인은 남아 있다. 서버 경로/락 파일에 대한 upstream 자체 접근이 있을 수 있다. 자동 대기나 종료를 하지 않는다.

참조: https://man.archlinux.org/man/wineserver.1.en

## 후속 검증 및 개발

실제 Wine 버전별 wineboot, 32/64비트/WoW64, 기존 prefix 동시 접근, GPU/IME/파일 접근, 초기화 완료 신호 및 실제 메모리/전력 실측은 별도. 백업/복원은 외부 앱이 쓰는 동안 손상된 스냅샷을 만들지 않도록 실제 idle 검증 및 보존 계약을 먼저 확보해야 한다. 이 단계에서는 삭제/백업/복원/자동 종료를 제공하지 않는다. 전용 테스트는 임시 파일/디렉터리, 실제 flock과 mock subprocess를 사용한다. 별도 resident process가 없다.

공개 명세: https://man.archlinux.org/man/wineboot.1.en ; https://manpages.debian.org/trixie/wine/wineboot-stable.1.en.html

## Phase 0.7 엔진 연결

빈 새 관리 환경에 [명시적 Wine 엔진 연결](MALLOW-COMPAT-ENGINES.ko.md)을 설정하면 init/run/wait는 선택한 번들 entrypoint를 사용한다. 기존 연결 없는 환경은 시스템 경로 방식을 유지한다. 연결 변경이나 마이그레이션은 지원하지 않는다.
