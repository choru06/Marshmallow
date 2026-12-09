# Super Tap Ownership — 단독 Super 입력의 실행 승인

기준 main `89803b18d0a8aba6cf74be668e802a0a3b59988d`. 새 Super tap은 현재 수정자 상태만 보고 arm하므로 일반 키→Super, 왼쪽 Super→오른쪽 Super, 반복 press, 명시적 Super binding에도 단독 실행이 남을 수 있다. pointer button 이벤트의 backend entrypoint에서만 취소되어 직접 전달 경로와 gesture/tablet/lock 경계도 누락되었다.

- Smithay dispatch 직전 pressed_keys가 비었는지 확인, 단독 release도 확인. 모든 새 press는 기존 arm을 폐기한다.
- pointer/keyboard grab, compositor-owned contact, tablet contact, client gesture가 진행 중인 경우 승인하지 않는다. 명시적 binding이 실제 소비한 경우 implicit launcher를 폐기한다.
- pointer button 공통 경로, 유효한 gesture begin, tablet contact/button, keyboard removal, session lock/unlock에서 기존 승인을 폐기한다.
- 기존 실제 키 전달, 소비된 release, 접근성/단축키 및 lock 정책을 유지한다. 실제 앱 launch를 피하는 TestServer 회귀를 추가해 정상 arm, 역순 chord, 양쪽 Super, 직접 pointer 및 gesture에서 cancel을 검사.
- 로컬 Rust/Cargo toolchain과 GitHub DNS가 없어 Rust 실행 미확인. 실제 compositor CI에서 검증하기 전 draft 유지.
