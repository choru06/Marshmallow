# Gamma control: mmap table FD contract

기준 ea85ec5a15775cec6fbdb750ffbe4d824bf0d967. 신규 gamma handler는 set_gamma에서 read_to_end를 동기 호출합니다. 바이트 한도는 EOF 대기를 제한하지 않으므로 writer가 열려 있는 pipe/socket은 compositor event loop를 정지시킬 수 있습니다. 정상 memfd의 공유 offset이 끝에 있으면 잘못된 길이로 판정됩니다. [wlr protocol](https://wayland.app/protocols/wlr-gamma-control-unstable-v1)은 memory-mappable RGB table을 정의하고 [wlroots example](https://github.com/swaywm/wlroots/blob/master/examples/gamma-control.c)은 anonymous file을 mmap합니다.

FD metadata의 regular file/정확한 크기 검증, bounded read_exact_at(0), 마지막 크기 검증. 동일 OFD offset을 변경하지 않고 FD 소유권 RAII 보존. pipe/socket을 읽지 않음. 기존 invalid-gamma/release/reset 처리 유지. concurrent same-size mutation이나 FUSE regular file의 임의 blocking까지 해결한다고 주장하지 않음. Rust unit tests: 실제 memfd/offset/길이와 writer가 열린 pipe/socket. Rust compiler 미설치로 cargo 미실행. 별도 로컬 Linux FD oracle 검증은 PR에 기록.
