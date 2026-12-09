# 자동 잠금: 유휴 관측과 dispatch의 수명 경계

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. AutoLockState.considerLock은 watching/idle을 최초 한 번 확인한 뒤 attempted, worker epoch, message를 게시합니다. QML 동기 property signal에서 inhibition, 사용자 활동, 유휴 기간 또는 session이 바뀌어도 이전 코드가 helper를 시작할 수 있었습니다. 또한 bridge preflight의 time.monotonic 5초는 Linux suspend를 제외하여 resume 후 오래된 idle 관측으로 잠금할 수 있었습니다.

Non-notifying dispatch gate와 관측 generation/분 단위 정책으로 launch 전 publication마다 검사하고, retire는 영구적입니다. 이미 dispatch된 helper는 기존 소유권/보안 계약을 유지하며 이 PR이 취소한다고 주장하지 않습니다. Bridge preflight는 기존 _command_clock(CLOCK_BOOTTIME) 사용, suspend 포함. 기존 session/locker 재검증 및 guard, LockedHint duplicate suppression 유지. [Qt signal semantics](https://doc.qt.io/qt-6/signalsandslots.html), [Linux clock_gettime](https://man7.org/linux/man-pages/man3/clock_gettime.3.html).

V8 production QML 함수 3개 tests/22 assertions, 실제 Qt reentry fixture, Python preflight 경계 테스트(4.999/5/35초) 추가. Python/Qt 전체 실행 미완료. Dispatch 이후 최대 5초 동안의 idle 재검증은 현 IPC 프로토콜에서 지원되지 않으며 별도 후속 과제입니다.
