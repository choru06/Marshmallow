# 네이티브 세션 빌드 차단 복구

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. #1428의 실제 CI [stable build](https://github.com/choru06/Marshmallow/actions/runs/48225781816/job/148037004598) 및 [MSRV 1.80.1](https://github.com/choru06/Marshmallow/actions/runs/48225781816/job/148037004952)가 native-session feature에서 E0624 두 건으로 실패했습니다. `native_session.rs:316,338`의 device reset/removal이 sibling input module의 private `State::on_pointer_button`을 호출합니다. 이 파일은 #1428의 변경 대상이 아니며 main에도 동일한 두 호출 및 private 선언이 존재합니다.

기존 input dispatcher의 visibility만 pub(crate)로 확장. 동일 on_pointer_button body와 모든 callsite 유지, 외부 API/Wayland 권한 추가 없음. 직접 pointer.button()을 호출하면 modal/grab/버튼 상태 경계를 우회하므로 사용하지 않습니다. #1458에도 native device removal에서 같은 호출이 남아 있어 먼저 이 작은 PR을 병합한 후 HCI 통합 시 visibility 유지 필요. #1517 bridge fixture, #1416 runtime inventory와 독립.

검증: 원격 main과 후보의 input.rs를 비교해 주석/visibility 이외 바이트 동일 확인; native callsite 두 곳 확인. Rust 컴파일러 및 로컬 clone DNS 부재로 재빌드 미실행, 실제 CI stable/MSRV 재검증 필요. 이 변경은 compile blocker만 해결하며 기존 reset/device-removal의 런타임 동작 완전성을 주장하지 않습니다.
