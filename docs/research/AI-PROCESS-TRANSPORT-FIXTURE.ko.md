# 공개 기술 연구 38 — AI와 Native Intent의 실제 별도 프로세스 통신

2026-12-04 · AI-I02/I03 · [연구 33](AI-DOMAIN-INTEGRATION-FIXTURE.ko.md)
Linux 6.18.64 x86_64, Python 3.13.5. #15의 993416b 원본 protocol/core/providers와 #16 cc714d4의 core/intents를 이전 연구 임시 checkout에서 다시 git hash-object로 확인했다(각 blob은 연구 25/29/33 참조). **실제 #15 serve() 프로세스와 #16 CalculatorSession 프로세스를 별도로 실행**했다. Python subprocess의 private stdin/stdout pipe를 trusted parent가 소유한다. UI와 model endpoint는 실제로 분리된 외부 process가 아니라 parent의 분리된 함수 경로이며, OS-level 강제 격리 증거는 아니다.

## 15/15 실제 관측

| 시험 | 결과 |
| --- | --- |
| 서로 다른 child PID | 통과 |
| #15 hello | 통과 |
| 계산기 observation | valueRedacted |
| 계산기 preview | status/baseRevision만 |
| trusted pending | answer 5 |
| theme preview | revision 0 유지 |
| 모델 경로의 승인 호출 | scope 거부 |
| theme token → calculator | proposal-unavailable |
| calculator token → theme | proposal-unavailable |
| theme 승인 | jelly |
| calculator 승인 | completed |
| calculator replay | proposal-unavailable |
| theme Undo | milk, calculator answer 5 유지 |
| bool revision | stale-revision |
| theme revision 독립 | 2 |

두 child exit code 모두 0. request/response ID 검증 및 응답 읽기의 2초 deadline과 65536-byte cap을 harness에 적용했다. 작은 요청을 순차 전달하는 fixture로, 쓰기 deadline/동시 요청/실제 timeout 발생/상대 process의 악성 output/인증 실패를 시험하지 않았다.

## 재현 핵심

두 고정 checkout을 PYTHONPATH에 넣는다. 원본 #15 transport를 그대로 실행하고 #16에는 작은 JSON Lines wrapper를 둔다. 다음은 이번 실행을 재현하는 독립 fixture의 핵심이며 실제 제품에 추가된 adapter가 아니다.

```python
import os,sys,subprocess,json,select,time
# PYTHONPATH includes both pinned checkouts.
calc_code = r'''
import sys,json
from apps.native.intents import CalculatorSession,Rejected
from mallow_agent.protocol import pairs,nonfinite,MAX_FRAME
c=CalculatorSession();s=c.open()['sessionId']
ops={'observe':set(),'preview':{'revision','expression'},
     'pending':set(),'accept':{'proposalId','revision'},'state':set()}
while True:
    line=sys.stdin.buffer.readline(MAX_FRAME+1)
    if not line or len(line)>MAX_FRAME or not line.endswith(b"\n"):break
    try:
        x=json.loads(line,object_pairs_hook=pairs,parse_constant=nonfinite)
        op=x['op'];assert set(x)=={'id','op'}|ops[op]
        if op=='observe':r=c.observe(s)
        elif op=='preview':r=c.prepare(s,x['revision'],'calculator.preview',{'expression':x['expression']})
        elif op=='pending':r=c.pending()
        elif op=='accept':r=c.accept(x['proposalId'],x['revision'])
        else:r=c.state()
        y={'id':x['id'],'ok':True,'result':r}
    except Rejected as e:y={'id':x['id'],'ok':False,'error':{'code':e.code}}
    except (ValueError,AssertionError,KeyError,TypeError):y={'id':None,'ok':False,'error':{'code':'schema'}}
    print(json.dumps(y),flush=True)
'''
class Channel:
    def __init__(self,code):
        self.p=subprocess.Popen([sys.executable,'-u','-c',code],
          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
        self.buf=b'';self.i=0
    def call(self,op,theme=False,**kw):
        self.i+=1
        x={'id':str(self.i),'op':op,**kw}
        if theme:x['version']=1
        raw=(json.dumps(x)+'\n').encode();assert len(raw)<65536
        self.p.stdin.write(raw);end=time.monotonic()+2
        while b'\n' not in self.buf:
            dt=end-time.monotonic()
            if dt<=0 or not select.select([self.p.stdout],[],[],dt)[0]:raise TimeoutError
            b=os.read(self.p.stdout.fileno(),4096)
            if not b:raise EOFError
            self.buf+=b
            if len(self.buf)>65536:raise ValueError('frame')
        line,self.buf=self.buf.split(b'\n',1)
        y=json.loads(line);assert y['id']==str(self.i);return y
    def close(self):
        self.p.stdin.close()
        try:self.p.wait(timeout=2)
        except subprocess.TimeoutExpired:self.p.kill();self.p.wait()
        self.p.stdout.close()
t=Channel('import sys;from mallow_agent.protocol import serve;serve(sys.stdin.buffer,sys.stdout.buffer)')
c=Channel(calc_code)
def model(op,**kw):
    if op=='calculator.preview':return c.call('preview',**kw)
    if op=='calculator.observe':return c.call('observe')
    if op=='theme.preview':
        r=t.call('chat',theme=True,**kw)
        return {'ok':r['ok'],'status':'approval-required' if r.get('result',{}).get('proposal') else 'no-proposal'}
    return {'ok':False,'error':{'code':'scope'}}
try:
    assert t.p.pid!=c.p.pid and t.call('hello',theme=True)['ok']
    obs=model('calculator.observe')['result'];rev=obs['revision']
    assert all(x['valueRedacted'] for x in obs['nodes'])
    assert set(model('calculator.preview',revision=rev,expression='2+3')['result'])=={'status','baseRevision'}
    cp=c.call('pending')['result'];assert cp['answer']=='5'
    tp=t.call('chat',theme=True,prompt='젤리')['result']['proposal']
    assert t.call('theme.snapshot',theme=True)['result']['revision']==0
    assert not model('approval.accept')['ok']
    assert c.call('accept',proposalId=tp['id'],revision=rev)['error']['code']=='proposal-unavailable'
    assert t.call('approval.accept',theme=True,proposalId=cp['id'],revision=0)['error']['code']=='proposal-unavailable'
    assert t.call('approval.accept',theme=True,proposalId=tp['id'],revision=0)['result']['theme']['material']=='jelly'
    assert c.call('accept',proposalId=cp['id'],revision=rev)['result']['status']=='completed'
    assert c.call('accept',proposalId=cp['id'],revision=rev)['error']['code']=='proposal-unavailable'
    assert t.call('theme.undo',theme=True,revision=1)['result']['theme']['material']=='milk' and c.call('state')['result']['answer']=='5'
    assert model('calculator.preview',revision=False,expression='2')['error']['code']=='stale-revision'
    assert t.call('theme.snapshot',theme=True)['result']['revision']==2
finally:t.close();c.close()
assert t.p.returncode==c.p.returncode==0
```

## 적용 gate

[Python subprocess 문서](https://docs.python.org/3/library/subprocess.html)의 pipe deadlock 경고를 고려한다. production에서는 작은 순차 write 가정 제거, bounded async input/output 및 stderr drain, frame/ID/type 오류, child exit/timeout, generation 변경 및 unknown-outcome 처리. assert는 production schema 검증이 아니다. #16 wrapper의 pending/accept/state는 trusted parent 전용이며 provider에 노출하지 않는다. app instance/lease/approval UI를 실제 인증하고 #15의 theme 승인과 #16의 app 승인을 별도 domain으로 보존한다. 실제 #15/#16 QML UI/Wayland, provider network, sandbox는 미검증. 연구 33보다 실제 IPC 수준의 증거가 늘었지만 production 통합을 완료한 것은 아니다.
