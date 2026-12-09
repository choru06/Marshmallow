# 상세 오디오 믹서 기본 장치 선택의 publication 경계

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. VolumeState의 빠른 선택은 이미 non-notifying gate로 장치 retirement를 보호하지만 AudioDeviceState의 상세 선택은 pending/message/timer를 게시하고 그 뒤 PipeWire preference를 씁니다. 동기 property signal 중 장치 제거/재등장, nested selection 또는 provider의 현재 default 변경 시 폐기된 선택이 실행될 수 있습니다. #1604 이름/검색 개선과 별도입니다.

입력·출력별 gate, 실제 live object revalidation 및 transient retirement. 이미 target이 관측되면 중복 write 없이 완료, 같은 방향의 nested selection/cleanup reentry 거부. 반대 방향은 독립 진행. 기존 pending 교체, timeout 확인, 실제 장치 확인 후 current 표시, virtual filter 유지. [Quickshell Pipewire](https://quickshell.org/docs/v0.3.2/types/Quickshell.Services.Pipewire/Pipewire/)의 preferred default는 요청이고 관측 default는 별도임. 외부 변경 이후의 native provider write를 취소하는 기능은 아님.

V8 기존/신규 실제 production QML functions 10 tests/95 assertions. Qt regression 추가(미실행), 실제 PipeWire/Bluetooth hotplug 미검증.
