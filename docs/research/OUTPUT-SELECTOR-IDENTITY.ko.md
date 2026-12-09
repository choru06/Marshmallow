# 출력 변경의 전체 토폴로지 selector 검증

기준 a71d92b0f9588771014f91f1316386182dcb86b1. #1258 Niri 단계별 확인과 기존 안전 rollback 보존. 기존 parser는 enabled subset에서만 이름 중복을 검사했습니다. 특히 KWin은 CLI가 numeric ID를 받으므로 다른 이름의 disabled 출력이 같은 ID를 가지면 하나의 활성 화면으로 잘못 인정합니다. wlr output head 이름은 활성 상태와 무관하게 유일해야 합니다([protocol](https://wayland.app/protocols/wlr-output-management-unstable-v1)); [kscreen-doctor](https://github.com/KDE/libkscreen/blob/master/src/doctor/doctor.cpp)는 JSON과 output selector를 제공합니다.

전체 raw records의 name 및 KWin numeric ID를 필터 이전 검증. wlr 비활성 head의 이름도 검증. KWin connected 및 연결된 head enabled, Hyprland disabled의 비Boolean 오염을 거부. Hyprland disabled field 생략은 기존 버전 호환을 위해 유지. 정상 inactive head는 활성 결과/기존 UI에 추가하지 않음. Niri map-key identity와 JSON duplicate-field 검사는 그대로 유지. 새 IPC나 변경 명령 없음. 권한이나 connector name 재사용의 원자적 예약을 보장하지 않음.

회귀: 5개 backend parser, KWin disabled/connected alias, Hyprland disabled alias, wlr 양쪽 순서 및 정상 inactive, malformed state, 실제 CLI preview/apply에서 managed/write 미호출. 로컬 Python 실행 범위와 결과는 PR에 후속 기록. 실제 Wayland compositor 및 화면 복구 실기기 검증 미완료.
