# 공개 기술 연구 33 — 실제 Mallow AI / Native Intent 도메인 통합 fixture

2026-12-04 · AI-I02 · [연구 25](NATIVE-INTENT-SOURCE-VERIFICATION.ko.md) · [연구 29](AI-PROTOCOL-SOURCE-VERIFICATION.ko.md)
Linux 6.18.64, Python 3.13.5. 이전 연구의 임시 원본을 재사용하기 전 git hash-object로 다시 검증했다. #15 993416b의 core.py=2025e9d22d9a94f5c5b9448e4cc606312d616b88, protocol.py=011348bb080dac270b97183496a53cba90ff5f92, providers.py=412b11d797b92e366321aa75cb99d3bff80b948c 및 #16 cc714d4의 core.py=cdf10fc477c9415b2ab142644f6e32e66dfa57e9, intents.py=c2064111ecbbd75fa92544ceb44c94d4c77c294b. 실행에서는 실제 Runtime/CalculatorSession 및 그 의존 모듈을 한 프로세스에 import했다. protocol.py는 hash 검증만 했다. IPC·UI·실제 provider는 이번 실행 범위가 아니다.

## 14/14 실제 검증

| 시나리오 | 결과 |
| --- | --- |
| 계산기 observe / prepare | 개인 입력 비공개, status만 |
| prepare 전후 상태 | 두 도메인 모두 불변 |
| 모델 경로의 approval.accept | scope 거부 |
| 테마 token을 계산기에 전달 | proposal-unavailable |
| 계산기 token을 테마에 전달 | proposal-unavailable |
| 테마 승인 | jelly |
| 테마 변경 후 계산기 proposal | 유지 |
| 계산기 승인 | answer 5 |
| 계산기 변경 후 테마 revision | 기존 1 유지 |
| 계산기 승인 재사용 | proposal-unavailable |
| 테마 Undo | milk 복원, 계산 결과 유지 |
| IME 조합 중 승인 | user-editing |
| 120초 proposal 만료 | proposal-unavailable |
| 300초 lease 만료 | session-closed |

## 재현 (두 고정 checkout을 PYTHONPATH에 각각 추가)

```python
import json
from mallow_agent.core import Runtime,Rejected as ThemeRejected
from apps.native.intents import CalculatorSession,Rejected as CalcRejected
now=[0]; theme=Runtime(clock=lambda:now[0]); calc=CalculatorSession(lambda:now[0])
session=calc.open()['sessionId']
class Router:
    def model(self,op,**args):
        if op=='theme.preview':
            reply=theme.chat(args['prompt'])
            return {'status':'approval-required','baseRevision':reply['proposal']['baseRevision']} if 'proposal' in reply else {'status':'no-proposal'}
        if op=='calculator.preview':
            return calc.prepare(session,args['revision'],op,{'expression':args['expression']})
        if op=='calculator.observe': return calc.observe(session,args.get('since'))
        raise ValueError('scope')
    def trusted(self,domain,proposal,rev):
        if domain=='theme': return theme.accept(proposal,rev)
        if domain=='calculator': return calc.accept(proposal,rev)
        raise ValueError('domain')
r=Router(); n=0
def ck(label,cond):
    global n
    assert cond,label;n+=1;print(label,'PASS')
def deny(label,code,fn):
    try:fn()
    except (ThemeRejected,CalcRejected,ValueError) as e:
        ck(label,getattr(e,'code',str(e))==code);return
    raise AssertionError(label)
p=theme.chat('젤리')['proposal'];t0=theme.snapshot();calc.edit('12345');rev=calc.revision
q=r.model('calculator.preview',revision=rev,expression='2+3');c=calc.pending()
ck('preview redacted',set(q)=={'status','baseRevision'} and '12345' not in json.dumps(r.model('calculator.observe')))
ck('no mutation',calc.state()['expression']=='12345' and theme.snapshot()==t0)
deny('model approval forbidden','scope',lambda:r.model('approval.accept',proposal=p['id'],revision=0))
deny('theme token cannot approve calculator','proposal-unavailable',lambda:r.trusted('calculator',p['id'],rev))
deny('calculator token cannot approve theme','proposal-unavailable',lambda:r.trusted('theme',c['id'],0))
ck('theme accepted',r.trusted('theme',p['id'],0)['theme']['material']=='jelly')
ck('calc proposal survives theme revision',calc.pending()['id']==c['id'] and calc.revision==rev)
ck('calc approved',r.trusted('calculator',c['id'],rev)['status']=='completed' and calc.state()['answer']=='5')
ck('theme revision independent',theme.snapshot()['revision']==1)
deny('calc replay','proposal-unavailable',lambda:r.trusted('calculator',c['id'],calc.revision))
ck('theme undo independent',theme.undo(1)['theme']['material']=='milk' and calc.state()['answer']=='5')
r.model('calculator.preview',revision=calc.revision,expression='9+1');c=calc.pending();calc.set_composing(True)
deny('IME rejects approval','user-editing',lambda:r.trusted('calculator',c['id'],c['baseRevision']))
calc.set_composing(False);r.model('calculator.preview',revision=calc.revision,expression='9+1');c=calc.pending();now[0]=120
deny('expired proposal','proposal-unavailable',lambda:r.trusted('calculator',c['id'],c['baseRevision']))
now[0]=300;deny('expired session','session-closed',lambda:r.model('calculator.observe'))
print('TOTAL',n)
```

## 생산 adapter와 다른 점

Router는 연구 harness이며 실제 인증 경계가 아니다. trusted() 호출자를 OS가 검증하지 않고, schema validation, frame cap, concurrency, transport deadline, app generation, provider routing, UI consent 및 오류 envelope는 없다. theme proposal은 시험 harness가 Runtime에서 직접 받아 승인한다. model 쪽의 theme.preview 반환값은 설계 후보이며 이번 assertion에서 호출하지 않았다. 현재 #15가 calculator operation을 지원한다는 의미가 아니다.

다음: (1) UI-only 승인 routing에 domain/app instance/session/revision/proposal을 모두 binding, (2) 양쪽 원본 모듈을 실제 별도 프로세스로 실행하고 기존 JSON Lines 제한과 typed schema 적용, (3) provider에게 trusted channel 자체를 전달하지 않음, (4) reconnect/lock/suspend/timeout/partial frame 및 postcondition, (5) 기존 #15/#16 테스트와 중복 확인. 이 fixture는 원본 두 정책 객체가 독립적으로 동작한다는 증거이며 OS-level 격리 또는 제품 통합 완료 증거가 아니다.
