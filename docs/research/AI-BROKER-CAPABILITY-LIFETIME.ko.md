# 공개 기술 연구 08 — AI Capability Broker: 신원·파일 권한·lease 수명

2026-12-04 · AI-01 / R-AI-02 · [기존 연구](../archive/OS-TECHNOLOGY-RESEARCH-20261204.ko.md)
범위: 공개 Linux/Portal 명세, #15/#16 정적 소스 검토, 실제 로컬 AF_UNIX/파일 descriptor 실험. production broker나 sandbox 구현은 아님.

## 1. 기존 계약과 미해결 경계

[#15 protocol.py @993416b](https://github.com/choru06/Marshmallow/blob/993416b4642ca16c6ae827747732ae073a3196ce/mallow_agent/protocol.py)는 65536 byte JSON Lines, duplicate key 및 nonfinite 거부, host approval 명령 분리를 이미 갖는다. [#16 intents.py @cc714d4](https://github.com/choru06/Marshmallow/blob/cc714d48fba7597ed64ef7d90277acd60367c8e6/apps/native/intents.py)의 CalculatorSession은 injectable monotonic clock, 300초 session, 최대 120초 proposal, revision 및 직접 편집/IME 무효화를 갖는다. 둘을 유지하고 다음 단계의 IPC 인증과 권한 회수를 설계한다.

| 공개 근거 | 적용 |
| --- | --- |
| [unix(7)](https://man7.org/linux/man-pages/man7/unix.7.html) | AF_UNIX peer credentials(SO_PEERCRED) 및 SCM_RIGHTS; 연결 시 신원을 확인하되 같은 UID만으로 app 또는 사용자 승인 증명 불가 |
| [XDG Portal Security Model](https://flatpak.github.io/xdg-desktop-portal/docs/security-model.html) | sandbox app/신뢰된 세션 분리, 사용자 동의 및 fd/document ID |
| [Documents portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.Documents.html) | app별 grant/revoke 및 document ID; 영구 권한과 임시 작업 scope 분리 |
| [Landlock](https://docs.kernel.org/userspace-api/landlock.html) | 비특권 접근 제한; ABI별 권한 범위/기존 descriptor의 의미 확인. 완전한 IPC/network/GUI 격리가 아님 |
| [clock_gettime](https://man7.org/linux/man-pages/man3/clock_gettime.3.html) | Linux CLOCK_MONOTONIC은 suspend를 제외, CLOCK_BOOTTIME은 포함. 실제 시간 제한의 의미 정의 |
| [Flatpak 권한](https://docs.flatpak.org/en/latest/sandbox-permissions.html) | 파일·네트워크·D-Bus·display 권한 최소화, 전체 bus 접근 금지 |

## 2. 실제 실험: 열린 fd는 파일명 교체·삭제와 별개

임시 디렉터리에서만 실행했다. AF_UNIX socketpair로 SO_PEERCRED를 조회하고 동일 UID임을 확인했다. O_RDONLY로 연 파일을 SCM_RIGHTS로 전송하고 sender descriptor를 닫은 뒤 경로 이름을 교체하고 원래 inode를 unlink했다.

```python
import os,socket,struct,tempfile,pathlib
with tempfile.TemporaryDirectory() as d:
    p=pathlib.Path(d); f=p/"grant.txt"; f.write_text("original")
    a,b=socket.socketpair()
    _,uid,_=struct.unpack("3i",a.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
    print(uid==os.getuid())
    fd=os.open(f,os.O_RDONLY)
    a.sendmsg([b"x"],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,struct.pack("i",fd))])
    os.close(fd)
    _,anc,_,_=b.recvmsg(1,socket.CMSG_SPACE(4))
    rec=struct.unpack("i",anc[0][2][:4])[0]
    f.rename(p/"moved"); f.write_text("replacement")
    print(os.read(rec,100),f.read_text())
    os.unlink(p/"moved"); os.lseek(rec,0,0)
    print(os.read(rec,100))
    os.close(rec); a.close(); b.close()
```

| 관찰 | 결과 |
| --- | --- |
| peer uid == 자기 uid | true |
| 경로가 새 파일로 변경된 뒤 수신 fd | original |
| 현재 경로를 다시 읽음 | replacement |
| 원래 inode 경로 unlink 후 수신 fd | original |

socketpair는 동일 프로세스 fixture이고 별도 UID/프로세스 인증을 검증하지 않는다. 파일 descriptor를 전송하면 이미 열린 대상의 권한이 전달되고, sender가 fd를 닫거나 이름을 삭제해도 receiver가 가진 권한까지 회수되지 않는다. portal의 새 open 권한 철회와 이미 열린 fd의 수명도 구분한다. fd는 읽기 전용이라도 기존 파일 데이터를 읽을 수 있다.

**설계 결론:** revocable AI lease에서는 raw fd를 불신 provider/model/worker에 무제한 전송하지 않는다. trusted broker가 fd를 소유하며 bounded read/preview를 제공하는 방식을 먼저 검토한다. worker에 실제 fd가 필요한 경우 그 worker 자체를 별도 신뢰/격리 경계로 두고 종료 및 다른 복제 fd 유출 방지를 검증한다. 이미 모델에 전송한 데이터까지 취소로 회수된다고 표시하지 않는다.

## 3. 인증 및 권한 모델

- UI, broker, app adapter, provider, isolated worker를 역할별로 분리한다. provider의 연결 credential은 app 접근 권한이 아니다. local transport는 가능하면 부모가 만든 연결과 상속된 private channel을 사용하고, 공개 Unix socket은 XDG_RUNTIME_DIR 및 permission/peer check를 별도 검증.
- broker가 app instance/session/allowed capability와 사용자 승인 scope를 binding한다. 요청 ID는 replay 방지 권한 토큰이 아니다. opaque proposal/승인 토큰은 모델에게 노출하지 않는다.
- lease record는 session ID, app instance, generation, scope, action allowlist, deadline 및 revocation reason. 실행 직전에 scope/revision/owner/generation/expiry를 재검증; 결과는 실제 postcondition. timeout/연결 종료는 unknown outcome; 자동 재시도 금지.
- 파일 scope는 선택한 문서 및 필요한 read 범위로 한정한다. 경로 문자열의 prefix가 아니라 fd/document identity를 검증하고 symlink·rename·mount 변화에 대응한다. 불신 텍스트·파일명·접근성 name이 명령이나 권한 변경으로 변환되지 않는다.
- 세션 잠금/로그아웃/앱 종료/사용자 취소/절전에서 lease를 무효화한다. 명시적으로 suspend-aware deadline이 필요하면 Linux CLOCK_BOOTTIME 또는 sleep/resume 무효화와 monotonic을 결합. 현재 injectable monotonic clock의 단위와 정책은 테스트로 유지한다. 실제 suspend 검증 없이 기존 코드에 결함이 있다고 단정하지 않는다.

## 4. 실험 및 착수 순서

| ID | 시험 |
| --- | --- |
| AI-B01 | provider 없는 calculator transport, 동일 UID 다른 app/다른 session/replay/잘못된 revision 거부 |
| AI-B02 | Unix channel disconnect, oversized/partial JSON, duplicate key, fd 수신 count/type/CLOEXEC/ownership 확인 |
| AI-B03 | trusted broker file preview: 원본 rename/삭제/수정, grant revoke, output limit, 선택하지 않은 파일 접근 거부 |
| AI-B04 | sleep/lock/로그아웃/clock 변화 후 lease 폐기, 승인 중 IME와 사용자 편집, late reply 차단 |
| AI-B05 | 실제 sandbox worker의 file/network/bus/GUI 격리 및 worker 종료, 열린 fd 복제 여부 검증 |
| AI-B06 | 실제 AT-SPI/Portal의 최소 관찰, 승인된 visual session, revoke, 좌표 mapping, 부작용 postcondition |

처음에는 계산기 preview만 연결하고, 실제 메모/파일 읽기나 입력 조작은 추가 권한 설계 및 실기기 검증 이후에 진행한다. 임의 shell 실행이나 root input bypass는 제외한다. 실제 Linux fd/peer 동작은 확인했지만 #15/#16 통합 실행과 sandbox/portal 보안 검증은 하지 않았다.
