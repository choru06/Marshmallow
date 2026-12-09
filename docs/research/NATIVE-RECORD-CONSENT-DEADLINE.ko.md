# Native recording: suspend-aware consent deadline

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. native_record.proxy의 105s monotonic deadline은 suspend 시간을 제외하며 while 진입에서만 확인. socket read/select 혹은 이미 수신한 여러 event 처리 동안 만료되어도 이후 상태와 saved를 게시할 수 있었다. CLOCK_BOOTTIME 기반 deadline과 단일 guard를 요청 전, wait/recv 후, 각 buffered event 및 emit 직전에 적용. shell stdin lease/abort도 같은 경계에서 확인한다. 기존 R/S protocol, saved path 검증 및 compositor consent 정책 유지. 실제 suspend를 일으키는 테스트는 아니며 clock mock으로 deadline 경계 재현. 이미 compositor에서 게시된 파일을 삭제하거나 Rust recorder의 시간 정책을 바꾸지 않는다. #1600 Rust publication/#1624 result inode 검사와 독립.

실제 Linux Python socketpair/pipe suite: baseline 3 failures, candidate 8/8 pass (0.008s). 원본 Git blobs 6e93d2e9db9d30297ae9e7f1478a11ad30cb1b20 / 2bd166a72356fd0611fb205a6ff6714f4625156d 일치; candidate ddebbe1c58bd57e08fd0c097c6ea848a080a688f / 81a7ce00e23adc83a04b28783396b37ad0346af1 일치. 실제 Wayland compositor/절전/녹화 end-to-end 미실행. Draft.

후속 검증: 송수신 socket timeout도 min(2s, remaining budget)로 제한. 실제 socketpair 시험 추가, 최종 baseline 4 failures → candidate 9/9 pass (0.014s). 최종 blob c1243ed42c8d8d2561aa4eb0fc92a6b1abceb91a / 9f948b968b64a5a92ce87ae1d51437e3d54460a7. 동시 PR #1622와 범위 중복; 하나만 병합하고 event dispatch 직전 guard 및 socket I/O timeout regression을 함께 보존할 것.

## wave8-merge 통합 검증

위의 단독 PR 검증 및 병합 권고는 원본 기록이다. 통합본은 이미 HEAD에 있는 #1622의 `request_clock()`/`current()`를 유지하고, #1638의 일반 상태 및 `cancelled` 게시 직전 최종 검사만 보완한다. `CLOCK_BOOTTIME` 105초 기한, 요청/정지/수신 I/O의 `min(2s, remaining)` 제한, select/recv 후 검사, 버퍼의 각 이벤트 검사와 `saved` 직전 검사를 모두 유지한다. 두 PR의 테스트 메서드를 전부 보존하고, 이벤트 길이 검증 도중 만료/중단이 발생하는 회귀 테스트를 추가했다. 이 회귀 테스트는 수정 전 네 하위 조건에서 실패하고 수정 후 통과했다.

#1624는 `companion-shell/recording_result.py`와 `tests/test_recording_result.py`의 별도 결과 파일 읽기 경로에 적용되어 있다. 두 파일은 HEAD와 동일하게 보존했으며, 읽기 전 regular inode 검사 및 교체 거부 테스트도 실행했다.

WSL `Marshmallow`의 실제 Linux socketpair/pipe 검증:

- `python3 -B tests/test_native_record.py`: 14개 통과, 0.015초.
- `python3 -B tests/test_recording_result.py`: 11개 통과, 0.442초.
- AST 비교: HEAD/#1622/#1638의 테스트 메서드 누락 및 본문 변경 없음.

시간 경계는 모의 시계로 검증했다. 실제 절전, Wayland 녹화 end-to-end는 실행하지 않았다.
