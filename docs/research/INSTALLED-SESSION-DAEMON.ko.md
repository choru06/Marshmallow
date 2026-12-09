# 설치된 세션의 데몬 경로 일관성

기준 ea85ec5a15775cec6fbdb750ffbe4d824bf0d967. install_compositor.py는 compositor와 daemon을 같은 prefix/bin에 설치하나 생성된 launcher는 compositor만 절대 경로로 export합니다. start.sh는 MARSHMALLOW_DAEMON이 없으면 PATH의 marshmallow-daemon을 사용합니다. 로그인 매니저/사용자 정의 prefix에서 잘못된 버전의 daemon을 실행하거나 셸이 시작하지 못할 수 있습니다. --check도 소스 트리의 다른 빌드를 찾을 수 있어 실제 실행과 불일치합니다.

설치 launcher에서 MARSHMALLOW_DAEMON 기본값을 설치된 정확한 바이너리로 고정하고 기존 nonempty 사용자 override는 보존합니다. shell-quote 공통 경로 유지, PATH/환경 전역 변경 없음. 실제 생성 wrapper를 실행하는 테스트는 공백/따옴표 prefix, 미설정/빈/명시 override, --check를 검증하며 fake compositor만 사용합니다. 실제 login manager/Wayland 실행 미검증.
