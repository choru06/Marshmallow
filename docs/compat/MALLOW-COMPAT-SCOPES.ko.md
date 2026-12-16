# Mallow Compat — 명시적 사용자 scope 실행 및 계측 기반

기존 catalog 실행과 별도로 사용자가 명시 선택하는 systemd user transient scope 경로. #513의 cgroup 진단, #525의 PSS 관측, #522의 에너지 계측을 연결하기 위한 첫 실행 경계다. 기존 자동 실행 경로 변경 없음.

    python3 -B -m apps.compat.scopes plan APP_ID
    python3 -B -m apps.compat.scopes run APP_ID

catalog에 등록된 관리 Wine EXE 또는 AppImage만 지원. 외부 prefix, APK/MSI 설치, Steam, Waydroid, Flatpak/Snap 및 원격 서비스는 이 경로에서 제외한다. 일반 사용자, 실제 systemd user manager 및 systemd-run --expand-environment=no 지원(systemd 254 이상), unified cgroup v2, systemctl show 속성 지원이 필요하다. 지원하지 않으면 기존 실행 경로로 자동 fallback/retry하지 않는다. plan은 읽기 전용이며 실제 manager 지원 여부를 증명하지 않는다.

## 실행 경계

- UUID 기반 mallow-compat-...scope 이름과 고정 systemd-run --user --scope argv. memory/CPU/tasks accounting만 요청, 사용자 임의 property/command/limit 입력 불허. 기본 systemd의 기존 slice/OOM/로그아웃/종료 정책은 유지된다.
- scope 내부 Python helper가 같은 catalog ID로 계획을 다시 작성한다. parent 계획 digest와 비교(서명/인증 아님), 등록/엔진/파일/레시피 변경 감지. 기존 core.execute를 한 번 호출하여 관리 prefix 잠금, 환경 정책, identity 검증을 그대로 사용한다.
- /proc/self/cgroup의 unified membership이 정확히 신규 unit으로 끝나고, user systemctl show의 Id/ControlGroup/Transient/LoadState/ActiveState/SubState/InvocationID가 일치해야 실행. query는 4초/16KiB 제한. 불완전하면 앱 실행 거부. 임의 scope name 조회 CLI는 제공하지 않는다. _child는 내부 호출용이며 별도의 권한 상승이나 보안 경계가 아니다.
- 앱 실행 전과 직접 호출 반환 직후 scope accounting을 조회. 같은 InvocationID에서만 비교하며 counter unknown/overflow는 null. CPUUsageNSec 차이는 역행 시 null. MemoryPeak는 해당 scope의 누적 피크이며 앱 전용 PSS가 아니다. helper/쿼리 및 scope 내 다른 프로세스 비용도 포함한다. 결과는 앱 stdout과 분리한 stderr JSON, 앱 호출 반환 코드 유지. 후속 조회 실패는 앱 반환 코드를 바꾸지 않는다.
- systemd-run --scope는 foreground synchronous 실행이며 실제 앱 호출 종료 후에도 분리된 자식이 scope에 남거나 기존 Wine 서버/IPC 서비스가 다른 scope에서 작업할 수 있다. scope membership은 앱 전체 소유권이나 독점성의 증거가 아니다. all_processes_exited=null, app_scope_verified=false, safe_to_stop=false, safe_to_backup=false. 단일 호출과 accounting 관측만 확인.
- 앱 실행 시간을 임의 제한하거나 scope를 stop/kill/freeze/restart하지 않는다. 쿼리 helper의 기존 bounded_query 정리 외에는 명시적인 signal 없음. 터미널/OS의 기존 signal 및 systemd 자체 정책은 유지. 별도 resident daemon/polling/영구 레코드/자동 종료 없음.

## 후속

실제 systemd user session, scope 이동/분리된 Wine child, X11/Wayland/DBus/오디오, suspend, 로그아웃, 기존 manager 정책과 호환성 검증. scope의 실제 자식 전체 및 외부 작업의 lease/ownership 계약을 검증한 뒤에만 안전한 유휴 종료 제안 연결. 단위 테스트는 가상 query 및 subprocess 호출을 사용하며 실제 systemd scope를 생성하지 않는다.

Upstream: https://www.freedesktop.org/software/systemd/man/latest/systemd-run.html ; https://systemd.io/CONTROL_GROUP_INTERFACE/
