# 스냅 그룹 복원 파일 읽기 세대 검증

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 load는 O_NOFOLLOW/O_NONBLOCK 이후 regular file 확인을 했지만 open 이전에 이미 알려진 special inode를 거부하지 않았으며, 열린 inode의 읽기 중 변경/경로 교체를 검증하지 않았다. 이 파일은 compositor의 동기 group inventory/restore/auto-poll에도 사용된다. preflight lstat regular/size, O_PATH|O_NOFOLLOW로 metadata-only pin, regular/generation 검증 후 /proc/self/fd의 원 inode만 I/O reopen, reopen 및 decode 이후 dev/ino/len/mtime/ctime 검증과 pathname re-observation을 추가한다. atime은 읽기 자체가 변경할 수 있으므로 제외. 동일한 valid TOML/encoding, 32 KiB read bound, symlink 거부 및 기존 save 계약 유지. atomic rename이 완료된 다음 독립 load는 정상 수락한다. 새 의존성 없음.

한계: 마지막 검증 직후 변경되거나 동일 UID가 metadata/content를 직접 공격하는 경우를 완전히 차단하는 보안 트랜잭션은 아니다. path check/open 사이 교체도 O_PATH pin만 이루어지므로 검증되지 않은 특수 inode를 I/O open하지 않는다. Linux procfs가 필요하다. read 결과 세대 검증만 개선. 실제 Rust regression은 기존 save/load와 교체 inode, in-place size change, directory/socket/device 거부 포함, Rust 미실행. 실제 Linux 독립 smoke 결과는 PR comment에 기록. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml group_session::tests
```

후속 self-review: 기존 O_NONBLOCK만으로는 device open side effect를 방지할 수 없으므로 [open(2) O_PATH](https://man7.org/linux/man-pages/man2/open.2.html) 및 [rustix OFlags](https://docs.rs/rustix/1.1/rustix/fs/struct.OFlags.html) 계약에 맞춰 pinned read로 전환했다. 실제 Linux smoke 추가 결과는 PR comment. Rust regression: pin 이후 경로가 symlink로 교체되어도 원 inode만 reopen, symlink/device metadata-only pin 후 I/O reopen 거부. Rust 미실행.
