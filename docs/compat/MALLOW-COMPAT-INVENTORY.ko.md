# Mallow Compat Phase 0.3 — 명시적 설치 조회 및 정확한 앱 출처

2026-12-04 · COMPAT-R04 / COMPAT-T03 일부

## Flatpak

기존 flatpak ID 단독 실행 경로를 유지한다. 추가 engine flatpak-user / flatpak-system은 각각 사용자 및 기본 시스템 설치에 app/ID/ARCH/BRANCH ref를 요구한다. runtime/ ref를 거절하고 arbitrary option을 받지 않는다. run --user / --system 및 full ref로 전달하고 catalog 등록 때 engine과 ref를 함께 보존한다. 설치본의 commit, 실제 runtime readiness, 추가 named system installation은 아직 확인하지 않는다.

inventory flatpak은 명시적으로 두 개의 flatpak list --app --user|--system --columns=ref:full 명령을 순차 호출한다. stdout에서 app ref만 수집, 동일 source 안 중복 제거, 다른 source는 분리. 비정상 행은 partial, query failure/timeout은 source별 상태로 표시한다. 빈 성공과 조회 실패를 혼동하지 않는다. 소유한 앱 목록이며 사용자 이름/설치 경로/로그는 반환하지 않는다. 쿼리 사이 설치가 바뀔 수 있으므로 스냅샷이며 설치본을 pin하지 않는다.

## Waydroid

inventory waydroid는 명시적인 waydroid status 호출 1회. Session 및 Container만 읽고 IP/user/기타 로그는 반환하지 않는다. 두 값 RUNNING이면 reported-running, session STOPPED 또는 container STOPPED/FROZEN이면 not-running-or-frozen, 누락/알 수 없는 상태/중복은 보수적으로 unknown. Android boot complete, 앱 목록/ABI/GPU/권한/IME를 증명하지 않는다. 자동 session/container start/stop/freeze/unfreeze는 하지 않는다. 실제 Waydroid의 상태 명령이 D-Bus에 접근하거나 내부 로그를 기록할 수 있다는 한계가 있다.

## 자원 및 보안

doctor, plan, catalog list는 외부 상태 명령을 자동 호출하지 않는다. inventory는 별도 명시적 사용자 요청만 수행한다. 절대 경로로 찾은 엔진의 정해진 인수만 전달, shell=False, stdin/stderr DEVNULL, root query 거절, C locale, 각 명령 stdout 최대 256 KiB, 4초 deadline, timeout 시 생성한 query child만 종료하고 최대 1초 reap을 시도한다. shared engine 및 서비스에 kill을 보내지 않는다. 전체 명령 실행 시간은 Popen 시작/OS의 uninterruptible I/O 등으로 늘어날 수 있다. 상주 프로세스, timer, 자동 재시도 없음.

실제 Flatpak/Waydroid 설치 및 상태 명령 호환은 아직 미실측. 단위 테스트의 가짜 stdout/명령 인수 및 실제 Python query child timeout/출력 한도/종료 코드를 검증한다. 추가 named system installation, 정확한 installed commit/version, 실제 Waydroid package inventory/boot readiness 및 upstream session 통합은 후속.

공개 명세: https://docs.flatpak.org/en/latest/flatpak-command-reference.html 및 https://docs.waydro.id/usage/waydroid-command-line-options

## Android 앱 목록 (Phase 0.5)

`inventory android-apps`는 사용자 명시 요청 시에만 실행. 먼저 waydroid status로 session/container 모두 RUNNING임을 보고받아야 app list를 호출한다. 중지/동결/unknown이면 앱 조회를 건너뛰며, 조회 후 상태를 다시 확인하여 바뀌거나 불명확하면 결과 폐기. upstream app list 자체는 동결 상태에 대해 Unfreeze/Freeze를 할 수 있어 상태 확인과 실행 사이의 경합까지 방지한다고 주장하지 않는다. 자동 세션 시작이나 명시적 freeze/unfreeze 명령은 보내지 않는다. 각 호출 4초/256 KiB 한도(최대 세 번), 상주 없음.

Name/packageName/categories record의 형식·길이·제어문자·package ID를 확인하고 exact ID 기준 중복 제거; 이름 충돌 레코드는 제외. 이름은 표시용이고 실행 인수로 사용하지 않는다. 앱 이름과 ID만 반환하며 IP/계정/원시 로그를 노출하지 않는다. upstream가 오류에도 0으로 끝날 수 있어 빈 출력은 empty-or-unavailable로 표시한다. 전체 설치 패키지 목록, boot readiness, 앱 실행 가능성을 보장하지 않는다. 기존 inventory waydroid 상태 조회는 그대로 유지.

Upstream 계약: https://github.com/waydroid/waydroid/blob/main/tools/actions/app_manager.py 및 https://docs.waydro.id/usage/install-and-run-android-applications
