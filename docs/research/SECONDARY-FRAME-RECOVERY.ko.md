# 다중 출력 프레임 복구 및 주사율 계약

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. #927의 올림 주기 계약이 다중 출력 통합 이후 primary와 KMS 완료 경로에서 다시 floor/무검증 나눗셈으로 돌아왔습니다. #542의 독립 demand clock, #1451 보조 출력 입력 권한, #1461 커서 캐시는 유지합니다. [wp_presentation](https://wayland.app/protocols/presentation-time) refresh의 ns/Unknown 계약과 [Smithay Refresh](https://docs.rs/smithay/0.7.0/smithay/wayland/presentation/enum.Refresh.html)를 참고. 동일 interval_for를 모든 경로에서 호출합니다.

가상 secondary render 오류가 KMS fatal 경로를 호출해 primary까지 종료하던 분기를 분리합니다. 실제 KMS 실패는 기존 fail-closed, non-KMS는 해당 출력 damage reset + dirty retry, 잠금 확인은 실제 성공 후에만. 중단 중 출력 렌더 금지. 추가 타이머/의존성 없음.

V8 산술 모델: 1~1,000,000 mHz의 ceil 경계 1,000,000건 불일치 0. 59.94Hz 16,683,350→16,683,351ns, 144Hz 6,944,444→6,944,445ns; 0/음수는 Unknown. 이는 주기 산식 검증이지 실제 프레임 지연 측정이 아닙니다. 기존 TestServer socketpair에 secondary mode 제거/복원 및 lock 확인 회귀, multi_output 실제 Wayland 클라이언트 144Hz refresh assertion 추가. 로컬 cargo/rustc 및 GitHub DNS 부재로 Rust 컴파일/테스트 실행 불가. 기존 compositor CI에서 검증 필요. GPU·KMS 장애 주입, 장기 실패 재시도 부하 및 실기기 p95/p99 미측정.
