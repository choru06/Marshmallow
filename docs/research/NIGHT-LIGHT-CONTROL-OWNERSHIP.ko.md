# Night Light control completion ownership

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. Process.running=false부터 Qt.callLater(finishControl)까지는 아직 목적/결과가 미소비인 상태다. 그 사이 desired 변경이나 동기 알림으로 reconcile이 새 helper/control을 시작하면 기존 attach/write 결과를 잃거나 두 helper가 경쟁한다. controlPending은 실행·미소비 결과·등록/완료 guard를 함께 검사한다. 등록과 완료 시 non-notifying gate, 기존 결과를 전부 반영한 후 purpose를 반환한다. timer를 launch 전에 예약하고 failed start/timeout에서 결과 소비 경로를 유지한다. 기존 외부 helper 재사용, live-write 실패 후 자체 helper restart, 온도 계획/설정·재시도 정책 유지. #1532는 solar logic 별도.

실제 production QML JS 함수 대역 테스트: main 3 pass/2 fail -> 후보 5 pass/0 fail, 17 assertions. 실제 Qt regression 1개 추가(미실행). 실제 Hyprland/Wayland 및 Qt runtime 검증 미완료, Draft. 종료 중 별도 hyprctl 프로세스와 외부 helper의 실제 IPC 순서까지 보장하는 변경은 아니다.

자체 리뷰 추가: attachTriedChanged 자체의 재진입도 기존 등록 guard 이전에 helper를 시작할 수 있음. attachTried 게시를 runControl guard 안으로 이동. 최초 후보 1/6 실패 → 최종 후보 6/6 통과 (19 assertions). 최초 제출 test blob 2d57eabbc2bb87b101a54885079c65c44088e731는 실제 Node v22.16.0에서 추출한 production functions를 사용해 5/5 통과; 추가 테스트는 V8 대역 검증. 전체 QML runtime 아님.
