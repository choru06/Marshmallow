# 공개 기술 연구 06 — 시스템 서비스 이벤트·미디어·전원·알림

2026-12-04 · [전략](../OS-TECHNOLOGY-STRATEGY.ko.md)
범위: 공개 D-Bus 명세와 기존 코드 정적 대조, 독립 상태 계산. 실제 장치나 데몬 변경 없음.

## 1. 기존 마시멜로 기반

- [DeviceState.qml](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/DeviceState.qml)은 공유 snapshot, viewer별 상세 요청, mutation token, revision 및 늦은 읽기 검증을 이미 갖는다.
- [standalone services.rs](https://github.com/choru06/Marshmallow/blob/refactor/standalone/companion-shell/standalone/rust/src/services.rs)는 NetworkManager, BlueZ, UPower, PowerProfiles의 읽기·일부 제어와 구독, NameOwnerChanged를 사용한다. 기존 Rust 경로와 #14 계약을 확장하는 쪽이 신규 polling daemon보다 적합하다.
- [MediaState.qml](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/MediaState.qml)은 Quickshell MPRIS players, 재생 상태/사용자 선택, trackKey/revision, visible progress watcher를 이미 사용한다.
- [NotifierState.qml](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/NotifierState.qml)은 알림 제공자 전환과 실패 복원 절차를 갖는다. 기존 소유권 전환을 보존한다.

## 2. 공개 API와 적용 계약

| 서비스 | 공개 근거 | 적용 |
| --- | --- | --- |
| NetworkManager | [Wireless D-Bus 1.54.3](https://networkmanager.dev/docs/api/1.54.3/gdbus-org.freedesktop.NetworkManager.Device.Wireless.html), [AccessPoint](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.AccessPoint.html) | RequestScan 완료는 LastScan 갱신으로 확인; AP/active connection/무선 스위치/하드웨어 차단을 분리 |
| BlueZ | [Adapter1](https://kernel.googlesource.com/pub/scm/bluetooth/bluez.git/+/refs/tags/5.85/doc/org.bluez.Adapter.rst), [Device1](https://github.com/bluez/bluez/blob/master/doc/org.bluez.Device.rst) | 검색은 client별 session 공유, 자기 session만 release; paired/connected/서비스 준비를 구분 |
| UPower | [UPower](https://upower.freedesktop.org/docs/UPower/) | DisplayDevice/IsPresent/State/Percentage 사용; 배터리 없는 기기와 0% 구분 |
| Power Profiles | [UPower.PowerProfiles](https://upower.pages.freedesktop.org/power-profiles-daemon/gdbus-org.freedesktop.UPower.PowerProfiles.html) | 실제 Profiles만 표시, HoldProfile은 cookie release 또는 사용자 변경 등으로 종료; UI가 이전 값을 강제로 되돌리지 않음 |
| PipeWire | [PipeWire overview](https://docs.pipewire.org/devel/page_overview.html) | WirePlumber가 기본 graph routing 정책을 소유, node/metadata를 관찰하고 선택된 대상만 제어 |
| MPRIS | [Player interface](https://specifications.freedesktop.org/mpris/latest/Player_Interface.html) | Position은 microseconds, 지속 PropertiesChanged 대상 아님; Rate/PlaybackStatus/Seeked 기반 표시 |
| 알림 | [Desktop Notifications](https://specifications.freedesktop.org/notification/latest-single/) | replaces_id, expire_timeout(ms), close reason, capability 및 server ownership; 알림 본문은 불신 데이터 |
| logind | [Inhibitor locks](https://wiki.freedesktop.org/Software/systemd/inhibit/) | 절전 전 저장은 delay lock FD와 deadline이 필요; signal만으로 완료 보장 불가 |

NetworkManager LastScan은 CLOCK_BOOTTIME **ms**, AccessPoint LastSeen은 CLOCK_BOOTTIME **s**이다. 단위·clock domain을 명시하고 wall clock과 빼지 않는다. Never scanned(-1), unavailable, stale, available을 별도 상태로 표시한다. 요청을 보냈다고 새 검색 결과가 완료된 것으로 표시하지 않는다. SSID/BSSID, 장치명, 미디어 제목은 기본 진단 로그와 AI 자동 context에서 제외한다.

## 3. 서비스 수명/요청 계약

- 공용 service registry에 backend, unique owner, generation, capability, revision, freshness, last error를 둔다. UI와 데몬의 현재 소유자가 일치하는지 확인한다.
- 초기 구독과 snapshot의 경합을 해소하기 위한 generation/revision, buffered invalidation 및 재조회가 필요하다. 서로 다른 D-Bus 서비스의 read 결과가 원자적이라고 가정하지 않는다. 늦은 이전 owner 이벤트와 작업 응답은 버린다.
- detailed state는 화면에서 요구할 때 읽고, 이벤트 burst는 bounded coalescing한다. 변경 중 재조회/취소/timeout을 구분한다. 미지원은 오류 재시도 폭주 없이 표시.
- mutating action은 예상 revision과 대상 ID/권한을 확인하고 실제 결과를 재관찰한다. timeout이면 unknown outcome으로 재조회한다. 임의 명령 및 root helper를 대체 경로로 자동 실행하지 않는다.

직접 실행한 독립 JavaScript 판정 모델:

```js
const valid=(current,reply)=>
 current.owner===reply.owner && current.rev===reply.rev;
const now={owner:":1.20",rev:4};
console.log(valid(now,{owner:":1.10",rev:3})); // false
console.log(valid(now,{owner:":1.20",rev:3})); // false
console.log(valid(now,{owner:":1.20",rev:4})); // true
```

세 사례가 예상과 일치했다. 실제 동시성 테스트, owner별 요청 ID의 유일성/재연결, D-Bus queue 경계는 기존 Rust 및 QML fixture를 사용한 후속 검증 대상이다.

## 4. 미디어 상태와 재생 진행률

MPRIS의 Position은 매 frame 변경 신호를 보내지 않는다. 기존 Quickshell Mpris wrapper가 보간한다면 별도 D-Bus 위치 polling을 추가하지 않는다. wrapper가 없는 신규 backend는 anchorPositionUs, anchorMonotonicUs, Rate, PlaybackStatus, trackId, owner generation으로 표시만 보간하며 seek/track change/pause/resume/reconnect에서 다시 동기화한다. 길이 미지원인 live stream은 percentage 미표시.

직접 실행한 단순 합성 계산(길이 60초, anchor 12초, 1.5배속, 2초 경과): Playing 15초, Paused 12초, anchor 59초 Playing은 60초로 clamp. 이 식은 실제 플레이어의 Position 정확성을 증명하지 않는다.

```js
const pos=(anchor,rate,elapsed,status,length)=>
 Math.max(0,Math.min(length,anchor+(status==="Playing"?rate*elapsed:0)));
console.log(pos(12e6,1.5,2e6,"Playing",60e6));
console.log(pos(12e6,1.5,2e6,"Paused",60e6));
console.log(pos(59e6,1.5,2e6,"Playing",60e6));
```

SetPosition은 실제 현재 track ID와 CanSeek를 확인하고 다른 player/track으로 바뀌면 폐기한다. 알림/아일랜드의 우선순위는 미디어, 타이머, 사용자 요청, 긴급 상태의 명시적 정책으로 정의하고 자동 재생·자동 클릭을 하지 않는다.

## 5. 구현 티켓

| ID | 작업 및 검증 |
| --- | --- |
| SYS-01 | existing DeviceState/Rust 상태 bridge의 owner·generation·revision 통합; old reply, owner 교체, signal burst, disconnect |
| SYS-02 | Wi-Fi scan completion/units, rfkill·AP 제거·동일 SSID·timeout; 기존 저장 연결 범위 우선 |
| SYS-03 | Bluetooth discovery lease, 복수 adapter와 다른 client discovery, paired/connect 분리; 실제 pairing 동의 |
| SYS-04 | 실제 power profile 목록·hold release 및 사용자 변경 우선; 배터리 없는 장치 |
| SYS-05 | MPRIS track change/seek/live stream/paused/배율, player 교체; 숨김 상태에서 progress timer 비용 |
| SYS-06 | notification ID replace, provider ownership, timeout 단위, close event, 기존 알림 복원 |
| SYS-07 | 실제 절전/복귀와 지연 저장·장시간 연결 시험; 통신이 끊기면 이전 데이터/권한 무효화 |

공개 명세와 마시멜로 코드를 비교했고 3개 owner/revision 사례와 3개 media 계산 사례를 실행했다. 실제 Wi-Fi/BT/오디오/알림 서버/전원/절전 환경은 미실행이다.
