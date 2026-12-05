# 공개 기술 연구 14 — AI 브로커 로컬 IPC 검증

2026-12-04 · AI-B01/B02/B04 · P0 · [권한 수명 연구](AI-BROKER-CAPABILITY-LIFETIME.ko.md)
환경: Linux 6.18.64 x86_64, Python 3.13.5. 실제 AF_UNIX 연결을 생성하고 별도 Python 프로세스에서 요청을 전달했다. 단, 마시멜로 #15/#16 코드 자체를 실행/연결한 것이 아니라 독립적인 preview-only fixture다. 실제 app identity 인증, sandbox, provider, UI 승인, Portal은 미구현이다.

## 1. 소스 및 경계

[#15 protocol.py](https://github.com/choru06/Marshmallow/blob/993416b4642ca16c6ae827747732ae073a3196ce/mallow_agent/protocol.py)의 strict JSON Lines/65536-byte 프레임 및 [#16 intents.py](https://github.com/choru06/Marshmallow/blob/cc714d48fba7597ed64ef7d90277acd60367c8e6/apps/native/intents.py)의 300초 lease/revision/120초 일회 proposal은 유지한다.

[unix(7)](https://man7.org/linux/man-pages/man7/unix.7.html)의 SO_PEERCRED는 연결 시 peer의 PID/UID/GID를 제공한다. 실제 별도 프로세스에서 connect한 채널에 대해 Popen PID 및 현재 UID와 일치함을 확인했다. 그러나 동일 UID의 다른 연결에도 유효한 credential이 존재한다. fixture의 allow flag는 trusted harness가 정한 합성 권한이며 OS가 app identity/동의를 인증한 결과가 아니다. 생산 코드에서는 별도 private channel과 신뢰된 app 등록, consent 및 session scope를 확인해야 한다. PID 값 단독 또는 UID 단독을 영구 권한으로 사용하지 않는다.

## 2. 실행 결과

| 요청 | 관측 결과 |
| --- | --- |
| 동일 UID, harness 미허가 | peer-not-authorized |
| 올바른 session/revision/preview | preview-only |
| 동일 request ID 재전송 | replay |
| 이전 revision | stale |
| apply 명령 | scope |
| 다른 session | lease |
| 중복 JSON 키 | schema |
| 256-byte fixture 프레임 초과 | frame |
| 합성 clock=300초 | lease |
| 명시적 revoke 이후 | lease |

10/10 기대 결과와 일치. 각 요청은 새 child 프로세스에서 실제 AF_UNIX SOCK_STREAM으로 전송, reply를 다시 받았으며 PID/UID를 확인했다. request ID를 fixture에서 한 번 소비했으나 #15의 기존 correlation ID 정의를 변경하자는 뜻은 아니다. 실제 프로토콜은 proposal/operation identity를 따로 설계한다. 256-byte는 작은 연구용 상한이며 실제 65536-byte 계약을 변경하지 않는다. clock은 합성값으로 expire/revoke를 비교했다.

## 3. 재현 코드

아래는 실행한 핵심 fixture의 재현용 정리본이다. 임시 디렉터리만 사용하고 실계정/네트워크/앱 상태 변경 없음.

```python
import os,socket,struct,tempfile,subprocess,sys,json
child='''import socket,sys
s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);s.connect(sys.argv[1])
s.sendall(sys.argv[2].encode()+b"\\n");s.shutdown(socket.SHUT_WR)
print(s.recv(4096).decode().strip());s.close()'''
with tempfile.TemporaryDirectory() as d:
    path=d+"/broker.sock"
    s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    s.bind(path);s.listen();s.settimeout(3)
    revision=7;consumed=set();authorized=True;now=0
    def pairs(items):
        out={}
        for k,v in items:
            if k in out: raise ValueError("duplicate")
            out[k]=v
        return out
    def run(req,allow=True):
        p=subprocess.Popen([sys.executable,"-c",child,path,req],
                           stdout=subprocess.PIPE,text=True)
        c,_=s.accept();c.settimeout(3)
        pid,uid,gid=struct.unpack("3i",c.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        assert pid==p.pid and uid==os.getuid()
        with c.makefile("rb") as f: line=f.readline(257)
        if not allow: result="peer-not-authorized"
        elif len(line)>256 or not line.endswith(b"\n"): result="frame"
        else:
            try:
                x=json.loads(line,object_pairs_hook=pairs)
                if set(x)!={"session","revision","op","id"} or type(x["revision"]) is not int or not isinstance(x["id"],str):
                    result="schema"
                elif x["session"]!="calc-1" or not authorized or now>=300: result="lease"
                elif x["op"]!="preview": result="scope"
                elif x["id"] in consumed: result="replay"
                elif x["revision"]!=revision: result="stale"
                else: consumed.add(x["id"]);result="preview-only"
            except (ValueError,TypeError): result="schema"
        c.sendall(result.encode()+b"\n");c.close()
        assert p.communicate(timeout=3)[0].strip()==result and p.returncode==0
        return result
    def req(id="1",rev=7,op="preview",session="calc-1"):
        return json.dumps(dict(session=session,revision=rev,op=op,id=id))
    assert run(req(),False)=="peer-not-authorized"
    assert run(req())=="preview-only"
    assert run(req())=="replay"
    assert run(req("2",6))=="stale"
    assert run(req("3",op="apply"))=="scope"
    assert run(req("4",session="other"))=="lease"
    assert run('{"session":"calc-1","session":"calc-1","revision":7,"op":"preview","id":"5"}')=="schema"
    assert run(req("x"*300))=="frame"
    now=300;assert run(req("6"))=="lease"
    now=0;authorized=False;assert run(req("7"))=="lease"
    s.close()
```

## 4. 다음 단계: 실제 #15/#16 adapter

- broker가 신뢰한 app instance로만 private endpoint를 연결. model/provider는 broker 승인 채널, socket path, fd, approval token을 얻지 않는다.
- app-owned revision과 prepare/accept를 별도 프로세스에서 연결하고 UI-only consent를 실제 사용자 동작으로 확인. 승인 시 lease, generation, app revision, IME 및 expiry 재검증.
- 기존 JSON Lines 제한, strict schema/UTF-8/nonfinite, 종료/partial frame, request deadline, duplicate key, bounded connection/read/replay cache, 전체 요청 수 및 동시성 시험. 현재 fixture는 이러한 production hardening 전체를 다루지 않는다.
- 같은 UID의 별도 비허가 app과 실제 격리 테스트, PID 재사용 및 권한 전파, app 재시작·lock/sleep/logout/revoke, timeout unknown outcome 후 재관찰. raw fd 전달은 [연구 08](AI-BROKER-CAPABILITY-LIFETIME.ko.md) 참고.
- 실제 app 실행에서 의미 기반 observe/preview가 완료되기 전 semantic/visual mutation을 확대하지 않는다.

**검증 수준:** 실제 로컬 socket transport 및 독립 정책 fixture 통과. 실제 #15/#16 통합/인증/권한 강제/사용자 승인 보안은 미검증.
