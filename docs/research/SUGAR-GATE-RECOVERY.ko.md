# Sugar Gate Recovery — main의 CI 기초 차단 복구

기준 main `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. #1700 native-apps run 48297892094의 PNG test 18 failures, #1707 runtime services run 48300032426의 settings snapshot mock error, everyday run 48300032497의 start inventory failure를 직접 로그에서 확인했다. 이 세 실패는 미디어·시트·입력 웰 등 디자인 변경을 검증하는 데 공통 장애가 된다.

- start.sh/doctor가 공통 사용하는 배포 명세에 ReachLayout.js, ThemeDraft.js, ThemeReadability.qml, WidgetLayoutMap.qml, app-icons/IconPolicy.js 추가. install_compositor.py는 설치 도구이지 실행 중 셸 의존성이 아니므로 명시적 비런타임 예외로 분류. 나머지 파일의 누락 검사는 그대로 유지.
- snapshot 테스트의 fdopen wrapper가 production closefd=False를 정확히 전달하고 성공/변경 감지 예외 경로의 fd 소유권 및 EBADF까지 확인하도록 수정. production 보안 검사는 변경하지 않음.
- PNG 테스트는 최신 uniform/binary/planar/스칼라 경로를 동일 독립 scalar oracle로 검증하고 실제 route 호출 횟수를 확인. binary alpha 사례도 추가. production 이미지 계산을 변경하거나 assertion을 제거하지 않음.

검증: 실제 Git tree의 389개 runtime 후보 및 417개 배포 경로를 대조, 예상 외 누락 6→0, 존재하지 않는 경로 0. Python full suite 미실행(로컬 clone DNS 제한), CI 필요. Board identity 및 Qt 6.10 ControlCenter 문제는 독립 결함이므로 여기서 통과 주장하지 않음.
