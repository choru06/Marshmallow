# 공개 기술 연구 29 — 실제 #15 AI 프로토콜·승인·Undo 검증

2026-12-04 · AI-I01/I02 · [Native Intent 원본 검증](NATIVE-INTENT-SOURCE-VERIFICATION.ko.md)
환경: Linux 6.18.64, Python 3.13.5. #15 고정 head [993416b](https://github.com/choru06/Marshmallow/tree/993416b4642ca16c6ae827747732ae073a3196ce)에서 다음 원본을 조회하여 임시 디렉터리에 재현하고 git hash-object로 일치 확인 후 실행했다. 실제 provider 네트워크·credential·설정 쓰기 없음.

| 파일 | blob SHA |
| --- | --- |
| [protocol.py](https://github.com/choru06/Marshmallow/blob/993416b4642ca16c6ae827747732ae073a3196ce/mallow_agent/protocol.py) | 011348bb080dac270b97183496a53cba90ff5f92 |
| [core.py](https://github.com/choru06/Marshmallow/blob/993416b4642ca16c6ae827747732ae073a3196ce/mallow_agent/core.py) | 2025e9d22d9a94f5c5b9448e4cc606312d616b88 |
| [providers.py](https://github.com/choru06/Marshmallow/blob/993416b4642ca16c6ae827747732ae073a3196ce/mallow_agent/providers.py) | 412b11d797b92e366321aa75cb99d3bff80b948c |

## 22/22 실제 검증

| 시나리오 | 관측 |
| --- | --- |
| hello | systemWrites=false |
| 중복 JSON key | invalid-json |
| NaN | invalid-json |
| 잘못된 UTF-8 | invalid-json |
| bool version | unsupported-version |
| calculator.preview 직접 요청 | unknown-op |
| 추가 필드 | invalid-fields |
| 공백 포함 request ID | invalid-id |
| newline 없는 frame | invalid-frame |
| 65536 bytes 초과 + 뒤 정상 frame | fatal, 뒤 요청 처리 없음 |
| newline 포함 정확히 65536 bytes | hello 성공 |
| 정상 newline이 있는 잘못된 JSON 뒤 정상 frame | 두 응답 |
| 젤리·라벤더 preview | 기존 theme/revision 유지 |
| bool revision 승인 | stale-revision |
| 승인 | 젤리로 변경 |
| 동일 승인 재사용 | proposal-unavailable |
| 다른 pending 승인 | proposal-unavailable |
| Undo | milk로 복원, revision 증가 |
| 합성 clock 120s | proposal-unavailable |
| pending 16개 이후 추가 | too-many-proposals |
| 합성 provider가 approval.accept tool 요청 | tool-denied, revision 불변 |
| 22회 적용 이후 20회 Undo, 추가 Undo | nothing-to-undo |

각 테스트는 원본 serve()를 BytesIO로 실행했다. 별도 프로세스/실제 IPC가 아니라 parser와 Runtime의 통합 offline 시험이다. request id는 correlation이고 proposal token과 다르다. 65536-byte frame cap은 newline을 포함한다. 잘못된 frame은 연결 종료하지만 정상 framing 안의 invalid-json은 뒤 요청을 처리한다. 실제 무기한 partial frame에 대한 transport deadline은 이 시험에 포함되지 않는다.

## 재현 코드 (고정 #15 checkout root)

```python
import io,json
from mallow_agent.protocol import serve,MAX_FRAME
from mallow_agent.core import Runtime
from mallow_agent.providers import ProviderReply,ToolCall
now=[0];r=Runtime(clock=lambda:now[0]);n=0
def check(label,cond):
    global n
    assert cond,label;n+=1;print(label,'PASS')
def line(op='hello',**kw):
    return (json.dumps(dict(version=1,id='x',op=op)|kw,ensure_ascii=False)+'\n').encode()
def run(raw,rt=r):
    out=io.BytesIO();serve(io.BytesIO(raw),out,rt)
    return [json.loads(l) for l in out.getvalue().splitlines()]
def call(op,**kw):return run(line(op,**kw))[0]
def err(label,raw,code):check(label,run(raw)[0]['error']['code']==code)
check('hello offline',call('hello')['result']['systemWrites'] is False)
err('duplicate',b'{"version":1,"version":1,"id":"x","op":"hello"}\n','invalid-json')
err('nonfinite',b'{"version":NaN,"id":"x","op":"hello"}\n','invalid-json')
err('UTF8',b'\xff\n','invalid-json')
err('bool version',line(version=True),'unsupported-version')
err('unknown op',line('calculator.preview'),'unknown-op')
err('extra key',line(approval=True),'invalid-fields')
err('bad id',line(id='bad space'),'invalid-id')
err('partial frame',line()[:-1],'invalid-frame')
check('fatal stops',len(run(b'x'*MAX_FRAME+b'\n'+line()))==1)
base=line()[:-1]
check('exact frame',run(base+b' '*(MAX_FRAME-len(base)-1)+b'\n')[0]['ok'])
check('recover after malformed JSON',len(run(b'{bad}\n'+line()))==2)
p=call('chat',prompt='젤리')['result']['proposal']
q=call('chat',prompt='라벤더')['result']['proposal']
check('preview only',r.snapshot()['theme']['material']=='milk' and r.snapshot()['revision']==0)
err('bool revision',line('approval.accept',proposalId=p['id'],revision=False),'stale-revision')
check('accept',call('approval.accept',proposalId=p['id'],revision=0)['result']['theme']['material']=='jelly')
err('replay',line('approval.accept',proposalId=p['id'],revision=1),'proposal-unavailable')
err('other pending invalidated',line('approval.accept',proposalId=q['id'],revision=1),'proposal-unavailable')
check('undo',call('theme.undo',revision=1)['result']['theme']['material']=='milk' and r.snapshot()['revision']==2)
p=call('chat',prompt='젤리')['result']['proposal'];now[0]=120
err('expiry',line('approval.accept',proposalId=p['id'],revision=2),'proposal-unavailable')
for _ in range(16):assert call('chat',prompt='젤리')['ok']
err('pending cap',line('chat',prompt='젤리'),'too-many-proposals')
class Bad:
    def respond(self,*a):return ProviderReply('x',ToolCall('approval.accept',{}))
rt=Runtime(providers={'bad':Bad()})
check('provider denied',run(line('chat',prompt='x',provider='bad'),rt)[0]['error']['code']=='tool-denied' and rt.snapshot()['revision']==0)
u=Runtime()
for i in range(22):
    p=run(line('chat',prompt='젤리' if i%2==0 else '라벤더'),u)[0]['result']['proposal']
    assert run(line('approval.accept',proposalId=p['id'],revision=i),u)[0]['ok']
for i in range(20):assert run(line('theme.undo',revision=22+i),u)[0]['ok']
check('undo cap',run(line('theme.undo',revision=42),u)[0]['error']['code']=='nothing-to-undo')
print('TOTAL',n)
```

## 다음 통합 계약

- 실제 #15 parser/Runtime 및 #16 CalculatorSession의 독립 revision/approval domain을 유지한다. theme의 Undo는 calculator/app 전체의 rollback이 아니다.
- 기존 host-only protocol의 approval.accept/reject/theme.undo를 model/provider endpoint에 노출하지 않는다. 실제 #16 hello/observe/prepare/pending/accept를 별도 app adapter로 연결하고 app instance/lease/revision/approval identity를 구분한다.
- JSON Lines의 frame cap과 actual transport deadline, 동시 요청/대기열, connection generation, result postcondition, timeout unknown outcome, credential/로그 redaction을 별개로 검증한다.
- production 구현에 앞서 기존 #15/#16 테스트와 이번 사례를 대조하고 duplicate tests를 정리한다. provider 오류나 unexpected tool에서 상태가 바뀌지 않는 조건을 유지한다.

실행한 것은 실제 3개 원본의 offline mock Runtime/프레이밍/승인 정책이다. UI와 인증된 transport, 실제 provider, #15/#16 연결, OS 권한 강제는 미검증이다.
