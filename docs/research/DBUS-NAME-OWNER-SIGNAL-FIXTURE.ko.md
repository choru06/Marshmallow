# 공개 기술 연구 47 — 실제 D-Bus NameOwnerChanged 이벤트 검증

2026-12-04 · SYS-01 / REC-P01 · [연구 40](DBUS-OWNER-LIFETIME-FIXTURE.ko.md)
Linux 6.18.64, Python 3.13.5, dbus-daemon/libdbus-1/dbus-monitor. 임시 private bus에서 실제 monitor의 startup 신호를 수신한 후 두 libdbus private connection을 등록하고 이름 획득/해제/교체/연결 종료를 실행했다. 사용자 session/system bus 및 실제 device service는 미사용.

| 실제 수신 NameOwnerChanged arg0 | old owner | new owner |
| --- | --- | --- |
| org.example.MallowFixture | empty | :1.1 |
| org.example.MallowFixture | :1.1 | empty |
| org.example.MallowFixture | empty | :1.2 |
| org.example.MallowFixture | :1.2 | empty |

정확히 4개 signal의 순서와 payload를 assertion으로 확인했다. 이전 연구 40의 GetNameOwner 조회에 실제 이벤트 수신 증거를 추가한다. unique name은 이 bus instance의 실제 값으로 재실행 때 달라질 수 있다.

## 재현 핵심

연구 40의 libdbus ctypes prototype/임시 bus 생성 및 두 connection helper를 그대로 사용한다. 두 connection을 열기 전에 다음 monitor를 시작했다.

```python
import os,subprocess,select,time,re
name='org.example.MallowFixture'
m=subprocess.Popen(['dbus-monitor','--address',address,
  "type='signal',interface='org.freedesktop.DBus',member='NameOwnerChanged',arg0='"+name+"'"],
  stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
data=b''
def until(needle):
    global data
    end=time.monotonic()+3
    while needle not in data:
        left=end-time.monotonic()
        assert left>0 and select.select([m.stdout],[],[],left)[0]
        b=os.read(m.stdout.fileno(),4096);assert b;data+=b
try:
    until(b'member=NameLost') # monitor startup 메시지 확인
    x,y=connect(),connect()
    u,v=[l.dbus_bus_get_unique_name(c).decode() for c in (x,y)]
    assert l.dbus_bus_request_name(x,name.encode(),4,None)==1
    until(('string "'+u+'"').encode())
    assert l.dbus_bus_release_name(x,name.encode(),None)==1
    assert l.dbus_bus_request_name(y,name.encode(),4,None)==1
    until(('string "'+v+'"').encode())
    l.dbus_connection_close(y);l.dbus_connection_unref(y);a.remove(y)
    end=time.monotonic()+3
    while len(re.findall(rb'member=NameOwnerChanged',data))<4 or not data.endswith(b'   string ""\n'):
        left=end-time.monotonic()
        assert left>0 and select.select([m.stdout],[],[],left)[0]
        data+=os.read(m.stdout.fileno(),4096)
    matches=re.findall(r'member=NameOwnerChanged\n\s+string "([^"]*)"\n\s+string "([^"]*)"\n\s+string "([^"]*)"',data.decode())
    assert matches==[(name,'',u),(name,u,''),(name,'',v),(name,v,'')]
finally:
    m.terminate();m.wait(timeout=3)
```

이 코드는 연구 40의 setup/cleanup과 함께 실행하는 진단용 축약이다. dbus-monitor의 사람이 읽는 output 형식/시작 신호에 의존하므로 실제 제품 parser로 사용하지 않는다. 생산에서는 Rust D-Bus library의 typed signal subscription을 사용한다.

## 적용

[D-Bus specification](https://dbus.freedesktop.org/doc/dbus-specification.html)의 well-known name/unique name/NameOwnerChanged는 실제 서비스 교체의 근거다. owner 변경 시 snapshot/action lease의 generation을 증가시키고 old owner의 늦은 reply를 폐기한다. subscribe 및 GetNameOwner 초기 snapshot 사이 race, bus reconnect/unique name 재사용, service 없는 동안 unknown/disable, user approval 및 실제 owner verification을 별개 처리한다. signal 구독 자체가 신뢰 경계나 사용자 승인이라는 의미는 아니다.

SYS-E01: 실제 library typed NameOwnerChanged stream 및 initial snapshot ordering. SYS-E02: 늦게 도착하는 method reply/owner 교체/bus reconnect를 실제 두 service process로 재현. SYS-E03: 기존 DeviceState/standalone service adapter 및 Portal에 연결하고 실제 장치/권한 확인. 실제 late reply, bus restart, NetworkManager/BlueZ/UPower/Portal 및 production integration은 미검증.
