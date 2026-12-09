# Wayland display proxy ownership

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. wl_registry global name은 현재 광고되는 global의 이름이며 wl_output proxy identity와 다르다. [Wayland protocol](https://wayland.freedesktop.org/docs/book/Protocol.html), [registry specification](https://wayland.freedesktop.org/docs/html/apa.html). 기존 Dispatch는 userdata인 global name으로만 output을 찾아 event를 적용했다. 제거된 proxy의 늦은 event가 같은 이름을 다시 사용한 새 output의 초기 done을 오염시키지 않도록 실제 bound proxy equality도 확인한다. 현재 관측하는 wl_output/legacy/idle protocol 이름 중 중복 광고는 feed.failed로 종료한다. 기존 done transaction, 128개 상한, 완전 inventory 정책, 정상 제거/재광고를 보존한다. #1548/#1588의 QML output 경계와 별개 daemon protocol ingress이다.

검증: 독립 V8 state/event 모델 5,000 traces ×48 events (240000); 후보 관측은 owner-filtered oracle과 동일, 이전 방식은 4841 traces에서 다른 최종 상태. 실제 Rust helper 회귀 2개 추가(늦은 Name/Scale/Done, duplicate, 정상 재광고), 기존 done 테스트 유지. Rust/Wayland 서버 통합 미실행, Draft. 신규 의존성 없음.

```sh
cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml wayland_outputs
```
