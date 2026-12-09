# 오디오 스펙트럼의 네이티브 모니터 정책

## 원인

PulseAudio의 `@DEFAULT_MONITOR@` 별칭을 `pw-record --target`에 그대로 전달하고 있었습니다. PipeWire의 target은 auto, 0, object.serial 또는 node.name입니다. 또한 최신 pw-cat은 stdout의 기본 컨테이너를 AU로 문서화합니다. 분석기는 헤더 없는 24 kHz mono s16 PCM을 전제로 합니다.

## 변경

- PulseAudio 경로는 유지합니다.
- 네이티브 경로에는 `stream.capture.sink=true`를 지정하여 WirePlumber의 출력 모니터 선택 정책을 사용합니다.
- `node.dont-move`, `node.dont-reconnect`, `state.restore-target=false`를 요청해 이전 캡처 장치 복원과 재연결을 억제합니다.
- `--raw`로 PCM 계약을 명시합니다.
- 사용자 정의 세션 매니저가 정책을 무시하는 환경에서 링크 자체를 강제로 검증하는 보안 경계는 아닙니다. 실제 PipeWire 환경에서 기본 출력/입력 동시 존재, 출력 제거, 기존 입력 대상 복원 여부를 추가 확인해야 합니다.

## 근거

- https://pipewire.pages.freedesktop.org/pipewire/page_man_pw-cat_1.html
- https://pipewire.pages.freedesktop.org/wireplumber/policies/linking.html
- https://pipewire.pages.freedesktop.org/wireplumber/resources/releases.html
- https://pipewire.pages.freedesktop.org/wireplumber/daemon/configuration/stream.html

## 검증

Rust 명령 생성 회귀 테스트를 추가했습니다. 이 작업 환경에는 Rust 및 PipeWire 런타임이 없어 실제 Rust 테스트와 오디오 라우팅 검증은 CI/실기기에서 필요합니다. 명령 구성만 정적 검사했습니다.
