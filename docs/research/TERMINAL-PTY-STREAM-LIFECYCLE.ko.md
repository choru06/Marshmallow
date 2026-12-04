# 공개 기술 연구 22 — 네이티브 터미널: PTY·세션·문자 스트림

2026-12-04 · KIT-01 / 앱 생태계 · [전략](../OS-TECHNOLOGY-STRATEGY.ko.md)
환경: Linux 6.18.64, Python 3.13.5. 실제 로컬 pseudoterminal과 별도 child 실행. 사용자 shell, 외부 명령, 네트워크 또는 제품 QML은 실행하지 않았다.

## 1. 기존 엔진과 UI의 경계

#16의 [네이티브 앱 기획](https://github.com/choru06/Marshmallow/blob/cc714d48fba7597ed64ef7d90277acd60367c8e6/docs/NATIVE-APPS.ko.md)을 존중한다. 마시멜로의 차별화는 공통 MallowKit 창/탭/색상/접근성과 작업 공간 연동이지, 완전한 VT terminal emulation을 처음부터 만드는 것이 아니다. MVP는 설치된 기본 터미널 실행 및 세션 recipe를 검토하고 이후 라이선스·성능·Qt/Wayland 통합을 검증한 엔진을 선택한다.

| 공개 근거 | 적용 |
| --- | --- |
| [pty(7)](https://man7.org/linux/man-pages/man7/pty.7.html) | master/slave, controlling terminal, job control; 단순 subprocess pipe와 다름 |
| [TIOCSWINSZ](https://man7.org/linux/man-pages/man2/TIOCSWINSZ.2const.html) | 행/열 변경과 foreground process group SIGWINCH |
| [Qt QProcess](https://doc.qt.io/qt-6/qprocess.html) | program/arguments/environment 및 종료 상태; 일반 pipe는 PTY/emulator가 아님 |
| [Konsole](https://konsole.kde.org/) | 기존 KDE 터미널과 세션/프로필·탭·split. 실제 embed 가능한 API와 라이선스 별도 조사 |
| [kitty shell integration](https://sw.kovidgoyal.net/kitty/shell-integration/) | 선택적 command boundary / CWD metadata, shell 지원에 의존 |
| [kitty clipboard protocol](https://sw.kovidgoyal.net/kitty/clipboard/), [clipboard_control](https://sw.kovidgoyal.net/kitty/conf.html) | 터미널 출력이 clipboard 요청을 전달할 수 있음. 접근은 명시적 정책/사용자 권한, 원격 shell 데이터도 불신 |

세션(PTY/process)·VT parser/screen buffer·renderer·tab UI·shell integration은 별도 계층이다. 기존 terminal engine을 사용하더라도 모든 control sequence, job control, IME, reflow, scrollback이 해결됐다고 가정하지 않는다. 실행 명령은 사용자가 직접 입력하거나 별도 승인한 argv로만 전달. import된 workspace/profile의 임의 command 문자열을 자동 실행하지 않는다.

## 2. 실제 PTY 실험

Python pty.fork()로 별도 child 생성, child는 SIGWINCH handler를 등록하고 READY를 출력한 뒤 입력 한 줄을 기다린다. parent가 TIOCSWINSZ를 rows=40, cols=120으로 적용하고 실제 signal 이후 child의 TIOCGWINSZ 결과를 확인한다. "go" 입력 후 child가 합성 한글+emoji를 출력하고 exit 7. parent는 EIO 및 waitpid 결과를 관찰했다.

```python
import os,pty,termios,fcntl,struct,signal,select,time,sys,errno
pid,master=pty.fork()
if pid==0:
    def size():
        return struct.unpack("HHHH",fcntl.ioctl(0,termios.TIOCGWINSZ,b"\0"*8))[:2]
    def changed(*_):print("RESIZE",*size(),flush=True)
    signal.signal(signal.SIGWINCH,changed)
    print("READY",flush=True)
    if sys.stdin.readline().strip()=="go":
        os.write(1,"가👩‍💻".encode()+b"\n")
    os._exit(7)
else:
    out=b""
    def wait_for(needle):
        global out
        deadline=time.monotonic()+3
        while needle not in out:
            left=deadline-time.monotonic();assert left>0
            if select.select([master],[],[],left)[0]:
                out+=os.read(master,1024)
    wait_for(b"READY")
    fcntl.ioctl(master,termios.TIOCSWINSZ,struct.pack("HHHH",40,120,0,0))
    wait_for(b"RESIZE 40 120")
    os.write(master,b"go\n")
    while True:
        if not select.select([master],[],[],3)[0]:raise TimeoutError
        try:
            data=os.read(master,1024)
            if not data:break
            out+=data
        except OSError as e:
            if e.errno!=errno.EIO:raise
            print("PTY EOF EIO");break
    _,st=os.waitpid(pid,0);os.close(master)
    print("exit",os.waitstatus_to_exitcode(st))
    print(out.decode().replace("\r",""))
```

| 관측 | 결과 |
| --- | --- |
| child readiness | READY |
| 리사이즈 signal 후 child 조회 | RESIZE 40 120 |
| 입력 echo 및 child 출력 | go / 가👩‍💻 |
| master의 마지막 read | EIO (Linux fixture) |
| waitpid 종료 코드 | 7 |

PTY EOF가 정상 종료 코드 0을 의미하지 않음이 확인됐다. 종료 상태와 stream drain을 별개로 관리한다. Linux EIO를 종료 후보로 처리하되 다른 오류/플랫폼/열린 slave 및 자식 process group을 검증한다. 이 코드는 신뢰된 단일 child fixture이지 production PTY supervisor가 아니다. 실제 구현은 모든 경로의 FD close/reap, bounded timeout, job control 및 비정상 child/descendant cleanup을 검증해야 한다.

## 3. 실제 UTF-8 분할 출력 실험

"가👩‍💻"를 UTF-8로 인코딩한 14 bytes를 한 byte씩 나눠 decoder에 입력. 독립 decode(errors=replace)와 incremental decoder 비교.

```python
import codecs
text="가👩‍💻";raw=text.encode()
dec=codecs.getincrementaldecoder("utf-8")()
x="".join(dec.decode(bytes([v])) for v in raw)+dec.decode(b"",final=True)
print(len(raw),x==text)
print(sum(bytes([v]).decode(errors="replace").count("\ufffd") for v in raw))
```

| 방식 | 실제 결과 |
| --- | --- |
| incremental decoder | 원문 정확히 복원 |
| byte별 독립 decode | replacement character 14개 |

VT control sequence도 arbitrary read boundary로 분리될 수 있다. 생산 emulator는 bytes와 parser state를 유지하며 chunk마다 새 decoder/parser를 만들지 않는다. UTF-8 처리와 escape sequence parsing 순서는 선택 engine의 계약에 따른다. grapheme과 terminal cell width는 또 다른 문제(조합 문자, emoji, East Asian Ambiguous, font fallback, terminal width policy). [연구 19](ACCESSIBILITY-SEMANTICS-GRAPHEMES.ko.md)의 글자 경계만으로 terminal column width를 결정하지 않는다.

## 4. 네이티브 터미널 계약 및 보안

- Session ID/generation, child PID/process group, PTY owner, rows/cols, cwd capability, exit status. 창/tab이 숨겨지면 렌더 갱신량은 줄일 수 있지만 출력 순서를 임의 삭제하거나 child를 자동 정지하지 않는다.
- bounded read/queue/scrollback, output burst에서 backpressure 및 damage update; screen grid는 parser 소유, viewport는 UI 소유. 큰 escape payload/이미지/OSC/DCS는 engine limit 및 timeout, 불명확한 sequence는 안전 처리.
- shell integration command blocks는 opt-in metadata; remote/program이 보내는 문자열을 신뢰할 수 있는 명령 기록 또는 권한으로 취급하지 않음. 명령 출력/환경변수/경로/비밀을 기본 진단 및 AI context에 넣지 않는다.
- clipboard 읽기/쓰기, hyperlink/notification/title change 등은 사용자 설정과 별도 정책. remote escape sequence가 자동 command 실행/클립보드 공개/파일 열기를 유발하지 않도록 제한한다.
- 세션 복원은 CWD/탭/레이아웃 등 사용자가 저장한 recipe를 복원할 뿐 종료된 process와 미완료 command를 자동 재실행하지 않는다. AI terminal 접근은 Native Intent와 별도 고위험 capability이며 MVP에는 포함하지 않는다.

TERM-01: Konsole 및 공개 terminal engine 후보의 라이선스/embedding/Qt/Wayland/IME 평가.
TERM-02: PTY resize/foreground group, partial UTF-8, EOF/EIO/exit, close/reap·descendant 및 timeout fixture.
TERM-03: ANSI/VT parser corpus, split/oversized escape, scrollback limits, terminal cell width, alternate screen.
TERM-04: 실제 MallowKit 탭/분할/focus/clipboard 정책 및 Orca, 한국어 IME, 장시간 출력 측정.
TERM-05: workspace recipe와 안전한 shell integration, 명시적 사용자의 실행/취소/종료 및 privacy.

이번 연구는 실제 단일 PTY child, 리사이즈와 종료, 14 byte Unicode stream을 검증했다. 완전한 터미널 emulator, GUI, shell integration, hostile process 및 실사용 환경은 아직 미검증이다.
