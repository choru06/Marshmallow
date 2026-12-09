# Native recording: descriptor-bound publication

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 Stage::verify/same_inode는 열린 inode를 확인하나 Stage::publish의 fs::hard_link는 source/destination pathname을 다시 해석한다. Linux [linkat(2)](https://www.man7.org/linux/man-pages/man2/linkat.2.html)와 [rustix linkat](https://docs.rs/rustix/1.1.4/rustix/fs/fn.linkat.html)의 descriptor 기반 계약을 이용한다. 부모 directory를 open하고 stage create/stat/cleanup/destination link 모두 해당 fd 기준으로 처리. 검증된 file fd의 procfs 경로를 SYMLINK_FOLLOW로 linkat 하므로 새 이름이 다른 inode를 가리켜도 그 inode가 게시되지 않는다. 이름 충돌은 원자적으로 실패. 부모 경로 변경은 verify/preflight/postflight에서 확인, 잘못된 성공 경로를 보고하지 않는다. 기존 0600, consent, session lock, encoder cancellation, file format 및 size 제한 유지. Linux procfs가 필요하며 현재 녹화 encoder도 /proc/self/fd/1 사용. 외부 의존성 추가 없음.

한계: 같은 UID가 파일의 내용을 직접 수정하는 경우나 검증과 unlinkat 사이의 임시 이름 교체까지 완전히 방어하는 보안 경계는 아니다. 부모 rename이 마지막 link와 postflight 사이에 발생하면 원래 디렉터리에 검증된 파일이 남을 수 있지만 새 디렉터리로 리디렉션되지 않으며 성공 경로를 반환하지 않는다. 모호한 파일을 사후 삭제하지 않는다. 일반 성공 경로는 이전과 동일.

검증: 실제 Linux libc linkat syscall 실험(컨테이너 Python ctypes)에서 열린 inode 정확한 게시, EEXIST 비덮어쓰기, 교체 임시 파일 보존, 부모 rename 후 원래 fd directory에만 게시 4개 확인. Rust 실제 Stage의 source replacement 및 parent replacement 회귀 2개 추가; 기존 collision/format 테스트 유지. cargo/rustc/실제 녹화/Wayland 미실행 Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml stage_
cargo test --locked --manifest-path compositor/Cargo.toml
```
