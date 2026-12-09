# 다중 출력 활성화 권한 일관성

## 원인과 수정
입력 hit test와 레이어 포커스는 실제 출력 전체를 순회하지만 activation_source는 기본 출력 LayerMap만 조회했습니다. 보조 출력에서 실제로 전달된 버튼 입력도 활성화 및 팝업 권한 장부에 기록되지 않는 구조적 불일치입니다. 출력 전체에서 매핑되고 버퍼가 있는 실제 루트만 반환하도록 수정했습니다. 입력 serial, client, focus, seat, lock, 만료 및 일회성 토큰 정책은 변경하지 않았습니다.

## 근거
- XDG Activation v1: https://wayland.app/protocols/xdg-activation-v1
- wlr Layer Shell: https://wayland.app/protocols/wlr-layer-shell-unstable-v1

## 검증
기존 단일 출력과 두 번째 가상 출력 각각에 실제 Wayland layer surface를 구성하고, 정상 포인터 경로로 클릭을 전달하는 socketpair 회귀 테스트를 추가했습니다. 동일 루트 popup authority 허용, 다른 client root 거부, 토큰을 넘겨 실제 창 활성화, unmap 이후 이전 popup authority 거부를 검증하도록 구성했습니다. 출력은 registry 순서가 아닌 server resource로 식별합니다. 기존 test fixture의 단일 output 필드는 유지합니다.

현재 실행 환경에서 Rust toolchain 및 Wayland 런타임을 사용할 수 없어 이 Rust 회귀 테스트의 컴파일/실행과 실기기 검증은 수행하지 못했습니다. 코드 변경 범위와 테스트 논리 검토만 완료했으며 CI 통과 전 병합하지 않습니다.
