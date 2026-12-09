# Window Rule Configure Ownership — 최초 창 설정과 실제 배치의 일치

기준 main `89803b18d0a8aba6cf74be668e802a0a3b59988d`. 기존 XDG initial configure는 당시 규칙의 size/maximized/fullscreen을 사용하지만 첫 buffer map은 최신 config/title/app_id를 다시 평가한다. 그 사이 reload나 metadata 변경이 오면 서로 다른 workspace/opacity/floating/size를 하나의 창에 섞을 수 있다. 클라이언트가 최초 configure 전에 maximize/fullscreen을 요청할 경우 explicit floating 또는 false rule도 이전 pending state를 제거하지 못했다.

- 최초 configure에서 RuleEffect snapshot을 저장한다. 매칭 없음도 명시적으로 저장하고 first map에서 consume. 다음 toplevel/새 configure는 새 snapshot. 최초 configure 이후 바뀐 metadata/rule은 현재 map의 이미 승인된 규칙을 변경하지 않는다. 따라서 app_id/title은 일반적인 XDG lifecycle대로 initial commit 전에 설정해야 한다.
- initial mode는 explicit floating > explicit fullscreen > explicit maximize > 남아 있는 client mode 순서. explicit false는 해당 mode만 거절, size는 normal일 때만 적용. superseded mode의 size 제거. 기존 mapped-window client 요청 처리와 workspace/opacity semantics 유지.
- 108개 mode 조합 unit regression 및 실제 XDG TestServer configure→reload→map, 다음 창의 fresh rule 적용 테스트 추가. 로컬 Rust/Cargo 부재로 실제 실행/컴파일 미확인. Draft CI 필요.
