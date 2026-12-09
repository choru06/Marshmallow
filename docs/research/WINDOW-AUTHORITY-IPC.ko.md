# 창 명령 권한 확인의 IPC 비용
기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 일반 창 명령은 현재 대상의 ID/appId, capability, per-window permission만 검사한다. 기존에는 매 명령/배치의 다음 대상마다 전체 관측 스냅샷을 가져와 창 제목·출력·포커스·작업공간까지 생성했다. 새 window_authority 경계는 관측용 스냅샷을 절대 대체하지 않고, Hyprland/Niri/Wayfire의 현재 창 목록(및 Wayfire의 동적 메서드 목록)만 읽는다. 기존 normalize와 동일한 identity 추출, 중복 거부, 세션 epoch/후속 대상 재검증 유지. 작업공간 관련 명령과 Wayland 직접 프로토콜 백엔드는 기존 경로 유지. Hyprland 권한 조회가 urgency 관측 집합을 수정하지 않는 것도 부수적 개선이다.

16개 창 닫기의 실제 IPC 요청 수 (명령 자체 포함, 소스 및 fixture의 검증 목표):
| 백엔드 | 전체 스냅샷 | 권한 조회 |
|---|---:|---:|
| Hyprland | 80 | 32 |
| Niri | 64 | 32 |
| Wayfire | 80 | 48 |

`cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml --test window_action_cost -- --nocapture`
동일 바이너리의 기존 전체 스냅샷 경로와 후보 권한 경로를 실제 Unix socket fixture로 각 5회 교차 실행한다. 요청 수 및 16개 실제 dispatch, 중복 ID의 무변경을 assert하고 시간 원자료를 출력한다. 별개 빌드의 전체 시스템 벤치마크나 실기기 측정은 아니다. 로컬 Rust 환경이 없어 작성 시점 미실행; CI에서 실행한다.
