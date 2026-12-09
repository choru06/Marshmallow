# 잠금 라우터의 원자적 의도 게시 및 절전 최종 경계

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. LockRouter의 pendingLock/pendingController/pending은 별도 QML notify로 게시된다. pendingChanged 등 동기 handler에서 provider 교체 시 이미 취소된 요청도 nativeLock.lock()을 새 객체에 보낼 수 있다. secure 확인 후 clearPending() 및 fallback notice() 역시 동기 provider 교체/ABA/reentrant request를 허용한다. 요청 kind, provider, controller, generation을 하나의 immutable-by-convention 객체로 게시하고 비통지 JS gate로 reservation/retirement/dispatch를 보호한다. 기존 native secure/bridge preflight, swaylock fallback, logind API, 암호/PAM 및 lock state 계약 유지. 이미 실행된 bridge는 기존 preflight 담당; 이 변경은 실행 직전의 라우터 의도만 보호한다.

검증: 실제 QML 함수 V8 테스트 7건/38 assertion PASS, main 4개 실패. 새 제공자 호출, secure retire 중 교체/ABA/unlock, 재진입, fallback notice 교체, 동기 secure 신호 및 기존 provider 교체 정책. Qt fixture 2개 추가, 실제 Qt/Wayland/suspend 미실행. Draft.

```sh
node --test tests/test_lock_router_identity.js
python -B tests/shell_components.py --require-runtime
```
