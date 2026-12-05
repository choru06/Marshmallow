# 공개 기술 연구 40 — 실제 D-Bus owner 수명과 서비스 교체

2026-12-04 · SYS-01 / AI-B02 / REC-P01 · [시스템 서비스 계약](SYSTEM-SERVICE-EVENT-CONTRACTS.ko.md)
Linux 6.18.64, Python 3.13.5. 실제 임시 dbus-daemon --session --nofork 및 libdbus-1.so.3의 private connection 두 개, dbus-send GetNameOwner를 실행했다. 사용자 세션 bus, 실제 NetworkManager/BlueZ/UPower/Portal에는 접속하지 않았다.

## 실제 관측

| 단계 | 결과 |
| --- | --- |
| 첫 연결의 이름 요청 | primary owner, :1.0 |
| 두 번째 DO_NOT_QUEUE 요청 | EXISTS, 기존 owner 유지 |
| 첫 연결 ReleaseName | 이름의 owner 없음 |
| 두 번째 요청 | primary owner, :1.1 |
| old owner와 동일 revision의 가상 응답 | 독립 equality guard에서 거부 |
| 두 번째 연결 종료 | 이름의 owner 없음 |

마지막 전 단계의 stale rejection은 정책 모델이며 실제 비동기 method reply 지연을 발생시킨 시험은 아니다. daemon 로그에 XDG_RUNTIME_DIR /run/oai 부재 및 fd limit 상향 권한 부족 경고가 있었으나 위 private bus 요청은 성공했다. 실제 NameOwnerChanged signal 수신은 이번 시험에서 관찰하지 않았다.

## 재현

```python
import ctypes as C,subprocess,re
l=C.CDLL('libdbus-1.so.3')
for name,ret,args in [
 ('dbus_connection_open_private',C.c_void_p,[C.c_char_p,C.c_void_p]),
 ('dbus_bus_register',C.c_int,[C.c_void_p,C.c_void_p]),
 ('dbus_bus_get_unique_name',C.c_char_p,[C.c_void_p]),
 ('dbus_bus_request_name',C.c_int,[C.c_void_p,C.c_char_p,C.c_uint,C.c_void_p]),
 ('dbus_bus_release_name',C.c_int,[C.c_void_p,C.c_char_p,C.c_void_p]),
 ('dbus_connection_close',None,[C.c_void_p]),('dbus_connection_unref',None,[C.c_void_p])]:
    f=getattr(l,name);f.restype=ret;f.argtypes=args
p=subprocess.Popen(['dbus-daemon','--session','--nofork','--print-address=1'],stdout=subprocess.PIPE,text=True)
a=[]
try:
    address=p.stdout.readline().strip();assert address
    def connect():
        c=l.dbus_connection_open_private(address.encode(),None);assert c and l.dbus_bus_register(c,None)
        a.append(c);return c
    x,y=connect(),connect()
    u,v=[l.dbus_bus_get_unique_name(c).decode() for c in (x,y)];assert u!=v
    name=b'org.example.MallowFixture'
    def owner():
        r=subprocess.run(['dbus-send','--bus='+address,'--print-reply','--dest=org.freedesktop.DBus',
          '/org/freedesktop/DBus','org.freedesktop.DBus.GetNameOwner','string:'+name.decode()],
          capture_output=True,text=True,timeout=2)
        return re.search(r'string "([^"]+)"',r.stdout).group(1) if r.returncode==0 else None
    assert l.dbus_bus_request_name(x,name,4,None)==1 and owner()==u
    assert l.dbus_bus_request_name(y,name,4,None)==3 and owner()==u
    assert l.dbus_bus_release_name(x,name,None)==1 and owner() is None
    assert l.dbus_bus_request_name(y,name,4,None)==1 and owner()==v
    assert {'owner':u,'rev':1}!={'owner':v,'rev':1}
    l.dbus_connection_close(y);l.dbus_connection_unref(y);a.remove(y)
    assert owner() is None
finally:
    for c in a:l.dbus_connection_close(c);l.dbus_connection_unref(c)
    p.terminate();p.wait(timeout=3)
```

## 기존 마시멜로 연결

[D-Bus 명세](https://dbus.freedesktop.org/doc/dbus-specification.html)의 well-known name과 unique name, GetNameOwner, NameOwnerChanged를 구분한다. 동일 well-known name의 새 서비스가 revision=1부터 시작할 수 있으므로 owner+bus connection generation+revision을 묶는다. signal subscription과 initial snapshot 사이의 race를 관리하고 이전 owner의 late reply/lease/action은 폐기. bus reconnect 시 unique name도 새 bus epoch에 한정한다. owner 확인은 app의 권한 승인이나 서비스 인증 전체를 대신하지 않는다.

현재 standalone services.rs와 DeviceState.qml에 있는 owner/mutation/revision 보호를 재사용한다. 다음 실제 시험은 NameOwnerChanged 구독 및 burst, delayed reply, service restart, 실제 device/portal capability, 사용자 권한·거부, bus daemon 재시작이다. 현재 fixture의 ctypes API를 생산에 신규 도입하자는 제안이 아니며 Rust D-Bus adapter 및 기존 Qt 경계를 우선한다.
