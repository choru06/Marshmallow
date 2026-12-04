# 공개 기술 연구 45 — 실제 AI IPC 프레임 장애·재시작·권한 폐기

2026-12-04 · AI-I02/I03 / REC-P03 · [연구 38](AI-PROCESS-TRANSPORT-FIXTURE.ko.md)
Linux 6.18.64, Python 3.13.5. #15 993416b의 원본 protocol.py/core.py/providers.py의 git hash-object를 다시 확인(011348bb080dac270b97183496a53cba90ff5f92, 2025e9d22d9a94f5c5b9448e4cc606312d616b88, 412b11d797b92e366321aa75cb99d3bff80b948c). 실제 serve()를 child의 stdin/stdout으로 실행했다. 합성 지연 child만 별도 코드이며 실제 provider/계산기 UI/네트워크 없음.

| 시험 | 실제 결과 |
| --- | --- |
| newline 없는 부분 프레임, 100ms 읽기 deadline | TimeoutError |
| 뒤 newline 전달 | 정상 응답 id=p |
| newline 있는 invalid JSON | invalid-json |
| 이어지는 hello | 정상 |
| preview proposal | revision 0 유지 |
| child SIGKILL 후 읽기 | EOFError |
| 새 child 시작 | revision 0 |
| 이전 child의 approval token | proposal-unavailable |
| 정상 close | exit 0 |
| 65536 bytes 초과 + 후속 정상 요청 | invalid-frame 1개, 후속 처리 없음 |
| 합성 child 300ms 지연, 50ms deadline | TimeoutError |
| 이후 읽기 | 늦은 응답 실제 존재 |

12/12 기대값. 부분 프레임 timeout은 parent fixture의 deadline이며 #15 serve 자체에 read deadline이 구현되었다는 의미가 아니다. 이전 token 거부는 새 Runtime의 state이며 이미 외부 앱에서 실행된 부작용이 rollback됐다는 뜻도 아니다.

## 재현 핵심 (고정 #15 checkout root)

```python
import os,subprocess,sys,json,select,time
CODE='import sys;from mallow_agent.protocol import serve;serve(sys.stdin.buffer,sys.stdout.buffer)'
MAX=65536
class C:
    def __init__(self,code=CODE):
        self.p=subprocess.Popen([sys.executable,'-u','-c',code],stdin=subprocess.PIPE,
          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
        self.buf=b''
    def send(self,b):self.p.stdin.write(b)
    def read(self,dt=2):
        end=time.monotonic()+dt
        while b'\n' not in self.buf:
            rem=end-time.monotonic()
            if rem<=0 or not select.select([self.p.stdout],[],[],rem)[0]:raise TimeoutError
            b=os.read(self.p.stdout.fileno(),4096)
            if not b:raise EOFError
            self.buf+=b
            if len(self.buf)>MAX:raise ValueError('frame')
        line,self.buf=self.buf.split(b'\n',1);return json.loads(line)
    def call(self,op,**kw):
        self.send((json.dumps(dict(version=1,id='x',op=op,**kw))+'\n').encode())
        return self.read()
    def close(self):
        if not self.p.stdin.closed:self.p.stdin.close()
        try:self.p.wait(timeout=1)
        except subprocess.TimeoutExpired:self.p.kill();self.p.wait()
        self.p.stdout.close()
def expect(exc,fn):
    try:fn()
    except exc:return True
    return False
c=C()
try:
    c.send(b'{"version":1,"id":"p","op":"hello"}')
    assert expect(TimeoutError,lambda:c.read(.1))
    c.send(b'\n');assert c.read()['id']=='p'
    c.send(b'{bad}\n');assert c.read()['error']['code']=='invalid-json'
    assert c.call('hello')['ok']
    p=c.call('chat',prompt='젤리')['result']['proposal']
    assert c.call('theme.snapshot')['result']['revision']==0
    c.p.kill();c.p.wait();assert expect(EOFError,c.read)
finally:c.close()
c=C()
try:
    assert c.call('theme.snapshot')['result']['revision']==0
    assert c.call('approval.accept',proposalId=p['id'],revision=0)['error']['code']=='proposal-unavailable'
finally:c.close()
assert c.p.returncode==0
p=subprocess.Popen([sys.executable,'-u','-c',CODE],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
out,err=p.communicate(b'x'*MAX+b'\n'+b'{"version":1,"id":"x","op":"hello"}\n',timeout=3)
assert len(out.splitlines())==1 and json.loads(out)['error']['code']=='invalid-frame' and p.returncode==0
c=C('import sys,time;sys.stdin.readline();time.sleep(.3);print(\'{"id":"x","ok":true}\',flush=True)')
try:
    c.send(b'{}\n');assert expect(TimeoutError,lambda:c.read(.05))
    assert c.read()['id']=='x'
finally:c.close()
```

## 생산 계약

timeout은 실행 실패 확정이 아니다. mutation/approval 요청은 unknown outcome으로 표시하고 세션/operation ID, connection generation, request ID 및 postcondition 재조회로 복구한다. 지연 응답을 다음 요청의 응답으로 처리하지 않는다. 새 generation에서는 기존 approval/token/관찰 결과를 폐기한다. preview-only/read-only도 재요청 조건과 사용자 권한을 재검증. 실제 production transport는 [Python subprocess](https://docs.python.org/3/library/subprocess.html) pipe deadlock 주의에 따라 bounded async write/read, stderr drain, timeout 시 cleanup/reap, queue fairness 및 cancellation을 검증한다. fixture는 작은 순차 write와 한 요청 ID를 재사용하므로 완전한 multiplexing/ID validation 구현이 아니다.

AI-F01: 실제 #15/#16 wrapper에 connection generation 및 correlation, stale response 및 unknown outcome 정책. AI-F02: blocking write/stderr burst/oversized response/timeout 중 실행 완료/child tree cleanup. AI-F03: 실제 승인 UI/lock/sleep/재접속 및 provider 격리. 기존 원본 또는 다른 PR은 수정하지 않았다.
