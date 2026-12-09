# 실제 세션 단축키 안내

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. [Windows 공식 단축키](https://support.microsoft.com/en-us/accessibility/windows/keyboard-shortcuts-in-windows)는 Ctrl+Shift+Esc 작업 관리자, [macOS 접근성 확대](https://support.apple.com/en-ca/guide/mac-help/mchl779716b8/27/mac/27)는 키보드 확대 접근을 문서화한다. Marshmallow는 생성 프로필에 이미 작업 관리자와 확대 초기화 키를 제공하지만 안내에서는 빠져 있었다. Niri의 최신 버전은 release-only modifier binding을 지원할 수 있으나 현재 Marshmallow 생성기는 그 바인딩을 작성하지 않는다. 이 PR은 실제 생성된 구성만 안내한다.

- Niri에서 Super 단독 앱 보관함 항목 제거, 사용자 정의 chord 유지.
- 생성된 작업 관리자 opt-in marker를 shell.sh에 export하고 미설치 프로필에서는 unset. 기존 세션은 marker가 없으면 표시하지 않는다(프로필 재생성 필요).
- 기존 magnifierAvailable marker와 실제 backend 조건으로 Hyprland Super+Alt+0 안내.
- 기존 KWin/Plasma·구형 프로필 호환 정책 및 실제 실행 바인딩 변경 없음. 이 PR은 수동 편집한 compositor 설정 introspection을 제공하지 않는다.
- 기존 검색, 스크린 리더 및 keycap에 같은 catalog를 제공한다.

검증: 원격 main JS를 V8에서 실행해 새 테스트 2개 모두 RED, 후보 2/2 GREEN (199 assertions; optional backend 96조합 × 2). Node 정식 테스트와 생성 프로필 및 QML 회귀를 추가했다. 전체 clone DNS 실패로 실제 Python 생성/Qt/Wayland 및 전체 suite 미실행. Draft.