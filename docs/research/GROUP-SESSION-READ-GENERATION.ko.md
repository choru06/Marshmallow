# 스냅 그룹 복원 파일 읽기 세대 검증

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 load는 O_NOFOLLOW/O_NONBLOCK 이후 regular file 확인을 했지만 open 이전에 이미 알려진 special inode를 거부하지 않았으며, 열린 inode의 읽기 중 변경/경로 교체를 검증하지 않았다. 이 파일은 compositor의 동기 group inventory/restore/auto-poll에도 사용된다. preflight lstat regular/size, open 이후 및 decode 이후 dev/ino/len/mtime/ctime 검증, pathname re-observation을 추가한다. atime은 읽기 자체가 변경할 수 있으므로 제외. 동일한 valid TOML/encoding, 32 KiB read bound, symlink 거부 및 기존 save 계약 유지. atomic rename이 완료된 다음 독립 load는 정상 수락한다. 새 의존성 없음.

한계: 마지막 검증 직후 변경되거나 동일 UID가 metadata/content를 직접 공격하는 경우를 완전히 차단하는 보안 트랜잭션은 아니다. path check/open 사이 교체에 대해 O_NONBLOCK/O_NOFOLLOW를 유지하나 장치 open 부작용 전부를 없애는 O_PATH 기반 전환은 이번 범위가 아니다. read 결과 세대 검증만 개선. 실제 Rust regression은 기존 save/load와 교체 inode, in-place size change, directory/socket/device 거부 포함, Rust 미실행. 실제 Linux 독립 smoke 결과는 PR comment에 기록. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml group_session::tests
```
