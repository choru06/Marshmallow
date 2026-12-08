# 공개 기술 연구 60 — 물리 DRM Lease의 획득·철회·종료

2026-12-07 · GPU-D03 / REC-S04. 신규 [#460](https://github.com/choru06/Marshmallow/pull/460) head cd050d8dcf08a265e2ae944847b4ee9553994424, #444 기반. [drm_lease.rs](https://github.com/choru06/Marshmallow/blob/cd050d8dcf08a265e2ae944847b4ee9553994424/compositor/src/drm_lease.rs) blob 78153288dd2b0b76dd384c3defde4b921befa853를 직접 읽었다. 실제 Wayland host lease/DRM device/cargo 없음. 이번 문서는 정적 비교이며 장치 검증을 보고하지 않는다.

## 현재 구현 범위

- acquire: 명시 절대 socket, connector name, registry/device enumeration 완료 후 동일 이름 중복 거부. connector ID로 선택. host가 제공한 lease FD만 KMS 경로로 전달. 별도 DRM master 획득 없음.
- poll_until: 각 단계 monotonic 5초 deadline, dispatch_pending 후 finished 우선 검사, poll EINTR 재시도, HUP/ERR/NVAL 및 timeout 오류. 이 deadline은 UnixStream::connect 자체의 별도 timeout이나 모든 GPU ioctl deadline을 의미하지 않는다.
- LeaseFd 이벤트는 finished가 아닐 때만 저장, Finished는 state.fd 제거. 실제 KMS File은 acquire에서 take한 별도 owner이므로 이후 revocation은 host socket 감시와 커널 결과 양쪽을 처리해야 한다.
- LeaseSession은 host connection과 lease proxy를 KMS lifetime 동안 유지한다. 정상 종료는 KMS output drop/disable 뒤 lease.destroy; 철회/disconnect 시 새 commit/disable을 금지한다는 PR 계약. 전체 drop order를 실기기로 검증할 필요가 있다.

[Wayland drm-lease-v1](https://wayland.app/protocols/drm-lease-v1)은 connector offer 및 요청, lease fd 또는 finished, hot-unplug/DRM master 상실에 따른 revoke를 정의한다. [DRM KMS](https://docs.kernel.org/gpu/drm-kms.html)의 lease는 지정된 DRM object에 대한 한정 권한이며 physical standalone session, 전체 GPU 권한 또는 화면 캡처 허가가 아니다.

| 단계 | 확인할 gate |
| --- | --- |
| 미광고/중복 connector | 사용자 명시 선택에만 요청, 자동 다른 출력 선택 없음 |
| grant와 finished 동시 dispatch | finished 우선, fd 폐기 및 output 미시작 |
| lease grant 후 topology 변경 | exact connector/CRTC/plane 검증, TEST_ONLY, 기존 출력 보존 |
| pending flip 중 revoke | 새 commit 및 disable 금지, stale feedback discard, 실제 kernel reference lifetime 존중 |
| 정상 종료 | 아직 유효한 lease에서만 disable, GPU/DRM resource 정리 후 host 반환 |
| host disconnect/renderer failure | 안전 종료, 동일 출력 자동 재요청/기존 화면 상태 복원 가정 금지 |

## 구현·실험 순서

LEASE-01: 실제 #460 headless fake host에서 미광고/denied/duplicate/withdrawn/timeout 및 grant+finished 같은 batch, 실제 fd close 확인. 아직 실행하지 않았다.
LEASE-02: 실제 호스트 compositor가 사용자 승인한 idle connector만 대상으로 opt-in 실기기, 장치 선택/PRIME/EGL import/KMS TEST_ONLY, page-flip·input fence/actual presentation. 주 화면, 로그인 세션 강제 takeover 금지.
LEASE-03: 실제 revoke/host death/hot-unplug/pending flip/lock 교차 및 cleanup. host의 새 DRM owner를 방해하지 않는지 확인. 사용자 시스템의 출력 변경은 별도 명시 승인.
LEASE-04: native standalone backend를 별도 단계로 설계: libseat seat/session/VT pause, libinput 장치 routing, udev hotplug, multi-output atomic state/GBM/format/modifier. #460의 lease 실험을 production VT 지원으로 승격하지 않는다.

기존 #444/#460 구현을 중복 작성하지 않는다. 실제 Rust/CI 및 물리 출력 검증은 남아 있다.
