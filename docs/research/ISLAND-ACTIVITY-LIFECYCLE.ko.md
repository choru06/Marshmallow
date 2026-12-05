# 공개 기술 연구 20 — Mallow Island의 Live Activity / Job Producer 계약

2026-12-04 · EXT-01 / KIT-01 / CREATOR-01 · [시스템 서비스](SYSTEM-SERVICE-EVENT-CONTRACTS.ko.md)
범위: 기존 Island/TimerState QML, ActivityKit·Android Live Updates·KJob 공개 API, 실제 실행한 독립 Python 상태 모델. 현재 셸에 producer를 등록하거나 실제 알림을 발송하지 않았다.

## 1. 기존 아일랜드를 확장한다

[Island.qml @4c5c224](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/Island.qml)의 primaryKind는 타이머 완료→음량→notice→타이머→미디어 순이다. paused media의 일정 시간 뒤 숨김, pin/expanded, presentationVisible, 퇴장용 held label/symbol을 이미 구현한다. [TimerState.qml](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/TimerState.qml)은 Date.now 기반 saved endsAt, backward clock 보정, suspend/restart catch-up, 집중 모드 DND 복원, 250ms ticker 및 완료 처리를 갖는다. 이 사용자 경험과 기존 설정을 유지하고 여러 작업 producer를 추가한다.

| 공개 근거 | 도입 아이디어 |
| --- | --- |
| [Apple ActivityKit](https://developer.apple.com/documentation/activitykit/displaying-live-data-with-live-activities) | start/update/end 및 staleDate, stale과 ended의 구별. 실제 iOS 내부 구현에 대한 주장이 아님 |
| [Android Live Updates](https://developer.android.com/develop/ui/views/notifications/live-update) | 사용자 시작·진행 중·시간 민감 활동을 승격하며 사용자 dismiss/demote 허용. 일반 알림을 전부 persistent activity로 승격하지 않음 |
| [KJob](https://api.kde.org/kjob.html) | processed/total amount의 단위 및 kill/suspend capability, result와 finished의 의미 차이 |
| [Desktop Notifications](https://specifications.freedesktop.org/notification/latest-single/) | replaces_id와 close reason, transient notification의 별도 수명 |

## 2. Producer 계약 (제안)

- 등록: 신뢰된 producer app instance, owner generation, 허용 kind 및 action capabilities, 사용자 opt-in. 공개 IPC에서 보낸 owner 문자열을 신뢰하지 않는다.
- Activity key: owner + generation + opaque activityId. revision은 단조 증가, 이미 종료된 동일 ID는 다시 활성화되지 않음. 새 작업은 새 ID.
- 상태: running/paused/completed/failed/cancelled. stale은 heartbeat/freshness의 presentation이며 원격 작업이 실패/종료했다는 뜻이 아님. provider가 disconnect되면 unknown/stale 표시 또는 보존 정책에 따라 숨김.
- progress: known(total>0, done>=0, done<=total, unit) 또는 indeterminate. frame/bytes/items/seconds를 혼합해서 합산하거나 허위 percent를 산출하지 않음. 실제 작업의 완료 이벤트가 권위이며 100% 표시가 completion의 증거는 아님.
- 표시: 기존 사용자 timer/volume/notice/media 우선순위 유지. 새로운 job은 opt-in 확장 슬롯에서 우선순위를 측정. 스팸 억제, 공정한 표시, 사용자 pin/demote/dismiss. dismiss는 화면 표시만 제거하며 실제 작업 cancel과 별개.
- action: 실제 producer가 지원하고 현재 revision/권한이 유효할 때 pause/resume/cancel/open 결과 등의 typed command만 노출. 승인 또는 재조회 후 결과 표시, timeout은 unknown. 알림 제목/진행 문자열을 명령으로 실행하지 않음.
- 표시용 clock과 지속 상태를 분리. 현재 TimerState의 wall-clock 재시작 복원 정책은 유지하되 신규 producer의 heartbeat TTL은 monotonic time을 사용. suspend 처리 및 reboot/persistence는 별도 정책. 완료·실패의 사용자 메시지와 개인 파일명은 lock 화면/AI scope에서 보호.

## 3. 실제 실행한 Python 상태 모델

Linux Python 3.13.5에서 합성 이벤트 7개와 view/reconnect 검사를 실행했다. producer 인증은 실제 OS가 아닌 fixture의 owner map이며 production broker가 아니다.

```python
from dataclasses import dataclass
@dataclass(frozen=True)
class Event:
    owner:str; generation:int; id:str; rev:int; state:str
    done:int|None; total:int|None; ttl:int=10
class Broker:
    def __init__(self):
        self.owners={"render":1,"copy":1};self.rows={};self.dismissed=set()
    def accept(self,e,now):
        if self.owners.get(e.owner)!=e.generation:return "owner"
        k=(e.owner,e.generation,e.id);old=self.rows.get(k)
        if old and e.rev<=old[0].rev:return "stale"
        if old and old[0].state in ("completed","failed","cancelled"):return "terminal"
        if e.state not in ("running","paused","completed","failed","cancelled"):return "state"
        if e.done is not None and (e.total is None or not 0<=e.done<=e.total or e.total<=0):return "progress"
        self.rows[k]=(e,now+e.ttl);return "accepted"
    def view(self,now):
        return [(e.owner,e.state if e.state in ("completed","failed","cancelled")
                or now<expiry else "stale")
                for k,(e,expiry) in self.rows.items()
                if self.owners.get(e.owner)==e.generation and k not in self.dismissed]
b=Broker();E=Event
cases=[
 (E("render",1,"a",1,"running",1,10),0,"accepted"),
 (E("copy",1,"a",1,"running",None,None),1,"accepted"),
 (E("render",1,"a",1,"running",2,10),2,"stale"),
 (E("render",1,"a",2,"running",11,10),2,"progress"),
 (E("other",1,"a",1,"running",None,None),2,"owner"),
 (E("render",1,"a",2,"completed",10,10),3,"accepted"),
 (E("render",1,"a",3,"running",2,10),4,"terminal")]
for e,t,w in cases:assert b.accept(e,t)==w
assert sorted(b.view(12))==[("copy","stale"),("render","completed")]
b.dismissed.add(("render",1,"a"));assert b.view(12)==[("copy","stale")]
b.owners["copy"]=2;assert b.view(12)==[]
assert b.accept(E("copy",1,"a",2,"completed",None,None),12)=="owner"
assert b.accept(E("copy",2,"a",1,"running",None,None),12)=="accepted"
```

| 실제 관측 | 결과 |
| --- | --- |
| render/copy의 동일 local id | 별도 row 두 개 |
| 중복 revision/범위 초과 progress/미등록 owner | 거부 |
| 정상 completion 후 더 높은 revision의 running | terminal 거부 |
| heartbeat 만료 | copy stale, render completed 유지 |
| 사용자 dismiss | render 표시만 제거 |
| copy owner generation 변경 | 오래된 row 숨김, old owner 거부, 새 활동 허용 |

7개 accept 및 5개 추가 view/accept assertion이 모두 통과했다. 구현 모델에는 타입/크기/TTL 상한, producer 등록 인증, quota, tombstone lifetime, action transport, persistence, dynamic totals/단위, terminal retention, 다중 thread가 없다. 그대로 생산 코드에 사용하지 않는다.

## 4. 단계별 구현

ACT-01: 기존 TimerState/MediaState/notice/volume adapter를 공용 presentation 모델로 감싸고 기존 우선순위/paused idle/held animation/키보드 테스트 유지.
ACT-02: render/file-copy 합성 producer, bounded queue 및 owner/revision/generation/freshness/terminal guard. tombstone과 expiry 및 ID 재사용 방지.
ACT-03: 사용자 dismiss/pin/demote, 여러 출력의 single state 및 독립 presentation, hidden/lock/privacy/reduced motion.
ACT-04: KDE Job Tracker 및 Blender handler의 실제 지원 경로 확인. 모든 작업을 D-Bus에서 읽을 수 있다고 가정하지 않는다. producer 인증·사용자 등록부터.
ACT-05: 실제 typed action, cancellation 결과, timeout/unknown, UI-only approval 및 AI 권한 분리.
ACT-06: 1/10/100 activity burst, 업데이트 coalescing(visual only), completion event 보존, 숨김 상태 CPU/RSS/IPC, 장시간 실측.

실제 Python 상태 모델은 검증했으나 기존 Island.qml에 통합하거나 Android/iOS/KDE Job의 실제 연결, 물리 디스플레이를 검증하지 않았다.
