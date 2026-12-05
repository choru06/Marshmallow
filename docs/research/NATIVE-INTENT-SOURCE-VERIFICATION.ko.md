# 공개 기술 연구 25 — 실제 #16 Native Intent 소스 검증 및 #15 연동 계약

2026-12-04 · AI-B01/04 · [브로커 IPC 연구](AI-BROKER-LOCAL-FIXTURE.ko.md)
환경: Linux 6.18.64, Python 3.13.5. 이번에는 독립 모형이 아닌 **실제 #16 소스**를 실행했다. GitHub connector로 고정 head cc714d48fba7597ed64ef7d90277acd60367c8e6의 두 파일을 조회해 임시 디렉터리에 옮긴 뒤 git hash-object를 실행, 아래 blob과 일치함을 확인했다. 소스는 저장소에 복제하여 추가하지 않았다. 외부 provider, Qt UI, 실제 #15 host 통신은 미실행.

| 실행한 파일 | Git blob SHA |
| --- | --- |
| [apps/native/intents.py](https://github.com/choru06/Marshmallow/blob/cc714d48fba7597ed64ef7d90277acd60367c8e6/apps/native/intents.py) | c2064111ecbbd75fa92544ceb44c94d4c77c294b |
| [apps/native/core.py](https://github.com/choru06/Marshmallow/blob/cc714d48fba7597ed64ef7d90277acd60367c8e6/apps/native/core.py) | cdf10fc477c9415b2ab142644f6e32e66dfa57e9 |

## 실제 추가 검증 19/19

| 시나리오 | 관측 |
| --- | --- |
| expression 12345가 있는 상태에서 observe | node valueRedacted, actions 없음, 값 비공개 |
| calculator.preview 2+3 | UI expression 유지, model reply에 status/baseRevision만 |
| trusted pending | answer 5 |
| 추가 prepare | approval-pending |
| UI accept | answer 5, revision 1회 증가 |
| 동일 approval 재사용 | proposal-unavailable |
| 사용자 edit 뒤 이전 approval | proposal-unavailable |
| 이전 revision prepare | stale-revision |
| IME composing prepare | user-editing |
| bidi control 포함 | invalid-expression |
| 0으로 나누기 | invalid-calculation |
| 다른 session | wrong-session |
| clock 120초 경계 | pending 없음 |
| 만료 proposal accept | proposal-unavailable |
| 20회 편집 후 과거 revision 요청 | history 밖 full snapshot |
| 현재 revision observe | delta, 변경 node 없음 |
| clock 300초 경계 | session-closed |
| 새 open | 새로운 session ID |
| 이전 lease observe | wrong-session |

## 재현 (실제 #16 checkout의 root에서)

```python
from apps.native.intents import CalculatorSession,Rejected
now=[0];c=CalculatorSession(lambda:now[0]);checks=[]
def ok(name,cond):
    assert cond,name;checks.append(name)
def deny(name,code,fn):
    try:fn()
    except Rejected as e:ok(name,e.code==code);return
    raise AssertionError(name)
s=c.open()['sessionId'];c.edit('12345');r=c.revision
obs=c.observe(s)
ok('redacted',all(n['valueRedacted'] and not n['actions'] for n in obs['nodes']) and '12345' not in str(obs))
def prepare(expr='2+3',rev=None,session=s):
    return c.prepare(session,c.revision if rev is None else rev,'calculator.preview',{'expression':expr})
reply=prepare()
ok('preview no mutation',c.state()['expression']=='12345' and set(reply)=={'status','baseRevision'})
p=c.pending();ok('trusted approval preview',p['answer']=='5')
deny('duplicate pending','approval-pending',prepare)
result=c.accept(p['id'],r)
ok('accept exactly one mutation',result['revision']==r+1 and c.state()['answer']=='5')
deny('replay','proposal-unavailable',lambda:c.accept(p['id'],r))
prepare();p=c.pending();c.edit('9')
deny('edit invalidates','proposal-unavailable',lambda:c.accept(p['id'],p['baseRevision']))
deny('stale revision','stale-revision',lambda:prepare(rev=0))
c.set_composing(True);deny('IME blocks prepare','user-editing',prepare);c.set_composing(False)
deny('bidi rejected','invalid-expression',lambda:prepare('1\u202e+2'))
deny('division zero','invalid-calculation',lambda:prepare('1/0'))
deny('wrong session','wrong-session',lambda:prepare(session='other'))
prepare();p=c.pending();now[0]=120;ok('proposal expiry boundary',c.pending() is None)
deny('expired accept','proposal-unavailable',lambda:c.accept(p['id'],p['baseRevision']))
base=c.revision
for i in range(20):c.edit(str(i))
ok('history fallback',c.observe(s,base)['kind']=='full')
ok('current delta',c.observe(s,c.revision)['kind']=='delta' and c.observe(s,c.revision)['nodes']==[])
now[0]=300;deny('lease expiry','session-closed',lambda:c.observe(s))
s2=c.open()['sessionId'];ok('new session',s2!=s)
deny('old lease','wrong-session',lambda:c.observe(s))
print(len(checks),checks)
```

## 실제 #15 transport와 정적 차이

[#15 protocol.py @993416b](https://github.com/choru06/Marshmallow/blob/993416b4642ca16c6ae827747732ae073a3196ce/mallow_agent/protocol.py) (blob 011348bb080dac270b97183496a53cba90ff5f92)는 trusted parent JSON Lines, 65536-byte 상한, hello/theme.snapshot/chat/approval.accept/approval.reject/theme.undo의 정확한 field allowlist 및 오류 구조를 사용한다. 아직 calculator.preview/observe operation은 등록되지 않았다. #16 CalculatorSession은 in-process host object로 sessionId, revision, hello/observe/prepare 및 trusted pending/accept/reject를 별도로 사용한다. 기존 #15 theme revision과 calculator revision은 다른 domain이다. #16의 proposal ID가 32자라는 사실만으로 #15의 기존 approval token과 같은 권한으로 취급하지 않는다.

| adapter 경계 | 제안 계약 |
| --- | --- |
| discovery | host가 선택한 calculator instance와 scoped session으로 제한, 기존 hello 버전 협상 유지 |
| observe | calculator session/revision, full/delta/baseRevision, node redaction 그대로 전달 |
| prepare | 정확한 allowlist, session, app revision과 typed expression 전달; model에는 status만 |
| UI pending | host-only 별도 채널, 실제 #16의 pending 결과를 승인 UI에만 제공 |
| UI accept/reject | app instance + proposal ID + baseRevision, app 자체 검증을 그대로 호출 |
| 종료/취소 | app close, host generation/lease 폐기, 다른 revision domain에 영향 금지 |

기존 #15 transport는 trusted parent 계약이므로 approval.accept가 프로토콜에 존재한다는 사실만으로 model 권한이 있다고 판단하지 않는다. 불신 provider에 host stream 자체를 주지 않는 구조가 필수다. #15/#16 통합에서는 approval routing을 (owner, app instance, session, proposal)로 명시하고 기존 theme action과 섞지 않는다. host가 실패 응답만으로 성공/재시도 판단하지 않고 실제 app postcondition을 재조회한다.

AI-I01: 위 19개를 실제 #16의 test suite에 추가할 가치 검토(기존 테스트 중복 확인 먼저).
AI-I02: #15와 #16 사이 새 IPC schema/adapter, model/host 명령 구분 및 별도 프로세스 fixture. 기존 theme path 회귀.
AI-I03: 실제 UI approval/IME, app 종료/잠금/절전, trusted channel 인증과 격리.

**증거 범위:** 실제 두 Python 소스의 offline app state 및 계산기 동작 확인. #15는 정적 소스 비교만 했으며, 양쪽 process 연결·UI·실제 provider·OS 강제 격리는 검증되지 않았다.
