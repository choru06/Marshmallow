# LockRouter: exact provider dispatch ownership

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 pendingLock/pendingController/pending 및 clearPending은 별도 동기 signal을 게시하며, 이 사이에 provider 변경/재진입 또는 lockFailed가 발생하면 이전 intent가 새 provider로 전달되거나 다른 요청을 정리할 수 있다. pendingIntent 단일 관측과 비통지 gate, 공급자 변경의 monotonic retirement, native lock 반환 이후 동기 secure/failure 처리, clearPending/notice 이후 actual bridge start 직전 동일 provider/secure 재검증을 적용. 기존 bridge의 session suspend-locked 재검증 및 swaylock 기본 정책 유지. #1566 AutoLockState와 별개. 잠금 해제 경로 변경 없음.

실제 QML 함수 V8: base 3 pass/4 fail, candidate 7 pass/0 fail, 31 assertions. Qt fixture 1개 추가. Qt/실제 logind/Wayland 미실행, Draft. 사용자/외부 provider 코드의 동기 callback은 gate를 통해 처리하며, 별도 프로세스에서 lock loss는 기존 bridge가 재검증한다.
