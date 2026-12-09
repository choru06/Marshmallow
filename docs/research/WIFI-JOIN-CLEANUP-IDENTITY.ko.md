# Wi-Fi 실패 정리의 시도 UUID 경계

#1322의 제한 병렬 조회를 유지하면서 같은 파일의 별도 안전성 결함을 수정한다. 기존 lost-reply cleanup은 요청 전 관측된 경로를 제외한 모든 같은 SSID/name profile을 삭제할 수 있었다. 외부 클라이언트가 AddAndActivateConnection과 경쟁해 같은 네트워크의 다른 profile을 생성하면 소유권 근거가 아니다.

- Linux /dev/urandom에서 16bytes를 읽어 RFC4122 v4 UUID 생성, AddAndActivateConnection의 connection.uuid로 명시. 새 dependency 없음. 실패 시 mutation 전 종료.
- returned path 또는 lost-reply에서 새 경로만 bounded 조회하여 exact UUID 확인. 기존 known path 제외, ambiguous/failed read 거부. 삭제 직전 GetSettings에서 UUID/type/name/SSID 모두 일치해야 단 한 번 Delete. 기존 owner 고정, deadline, secret, activation 및 cleanup reserve 유지.
- timeout/transport 불확실 응답 후 UUID가 보이지 않으면 cleanup-failed (뒤늦은 생성 가능), 명시적 거부 + 부재는 rejected. 알려지지 않은 결과를 삭제 성공으로 주장하지 않는다.
- 여전히 NetworkManager Delete 자체는 atomic compare-and-delete API가 아니며 최종 읽기와 쓰기 사이 서비스 측 경쟁은 남는다. timeout 후 뒤늦은 생성을 강제로 취소하지 않는다. 다른 profile UUID를 추측해 삭제하지 않는다.
- private bus fixture: same-name foreign profile created after preflight during refusal/lost reply/wrong returned path/timeout; foreign profile must survive, own UUID alone deleted when found. 256 UUID format/uniqueness regression. Rust toolchain 미설치로 compile/fixture execution CI 대기.
- API: https://networkmanager.dev/docs/api/latest/settings-connection.html ; https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.Settings.Connection.html
