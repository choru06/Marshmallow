# Workspace membership batch framing

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. protocols/marshmallow-window-workspace-v1.xml: begin/done 사이의 전체 membership만 이전 snapshot을 대체한다. 기존 Option<Membership>은 idle/unavailable/malformed를 구별하지 않아 nested begin이 손상된 prefix를 지우고 suffix를 게시하거나, unframed member가 이전 move authority를 유지한다. 명시적 Idle/Reading/Unavailable/Invalid batch 상태, 오류 즉시 current 폐기, done 이후 새 정상 batch로 회복. 정상 부분 수신 중에는 기존 완전 snapshot을 유지하며 빈 유효 inventory도 보존한다. daemon의 기존 identifier/rows/workspace/4096 제한과 실제 compositor source validation 유지. 새로운 wire message/의존성 없음.

독립 상태 모델과 prefix oracle: 32768개 길이 5 event traces, 163840번 publication 비교 일치. 이전 방식은 28304 traces에서 oracle과 차이. Rust 실제 Feed 회귀 추가(미실행). 전체 Wayland/Rust 검증은 CI 대기. Draft.
