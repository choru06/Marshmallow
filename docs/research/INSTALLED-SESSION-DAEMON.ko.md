# 설치된 세션의 데몬 경로 일관성

기준 ea85ec5a15775cec6fbdb750ffbe4d824bf0d967. install_compositor.py는 compositor와 daemon을 같은 prefix/bin에 설치하나 생성된 launcher는 compositor만 절대 경로로 export합니다. start.sh는 MARSHMALLOW_DAEMON이 없으면 PATH의 marshmallow-daemon을 사용합니다. 로그인 매니저/사용자 정의 prefix에서 잘못된 버전의 daemon을 실행하거나 셸이 시작하지 못할 수 있습니다. --check도 소스 트리의 다른 빌드를 찾을 수 있어 실제 실행과 불일치합니다.

설치 launcher에서 MARSHMALLOW_DAEMON 기본값을 설치된 정확한 바이너리로 고정하고 기존 nonempty 사용자 override는 보존합니다. shell-quote 공통 경로 유지, PATH/환경 전역 변경 없음. 실제 생성 wrapper를 실행하는 테스트는 공백/따옴표 prefix, 미설정/빈/명시 override, --check를 검증하며 fake compositor만 사용합니다. 실제 login manager/Wayland 실행 미검증.

## Wave 9 통합 검증

HEAD에는 launcher의 `MARSHMALLOW_DAEMON` 기본 경로 export가 이미 반영되어 있어 그대로 유지하고, 이 PR의 실제 wrapper 실행 회귀 검사를 추가했습니다. POSIX 셸 실행 검사는 POSIX 호스트에서 수행합니다. Wave 3의 포털 설정 설치·매니페스트·사용자 파일 보존, `[appearance]`/`[input]` 시작 설정 및 권장 실행 도구 검사를 유지했습니다.

검증 중 기존 설치 매니페스트는 포털 설정까지 5개 파일을 기록하지만 제거 허용 목록은 4개만 허용하는 불일치를 확인했습니다. 허용 목록에 설치된 `marshmallow-portals.conf`만 추가하여 정상 제거와 부분 실패 후 재시도를 복구하고, 사용자 포털 파일 보존 및 경로 검증을 유지했습니다. 수정 전 WSL 설치 검사 3개 실패, 수정 후 `python3 -B -m unittest tests/test_install_compositor.py` 29개 모두 통과했습니다. 실제 로그인 매니저/Wayland 세션 실행은 검증하지 않았습니다.
