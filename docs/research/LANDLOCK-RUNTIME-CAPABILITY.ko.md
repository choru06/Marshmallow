# 공개 기술 연구 35 — Landlock 런타임 지원 탐지와 실패 안전성

2026-12-04 · AI-B05 / CR-V02 / EXT-Z05 · [권한 수명 연구](AI-BROKER-CAPABILITY-LIFETIME.ko.md)
Linux 6.18.64 x86_64, Python 3.13.5. Linux 커널의 Landlock ABI probe 및 별도 child에서 no_new_privs 설정을 실제 실행했다. 실험 환경은 Landlock syscall에 ENOSYS를 반환했으므로 실제 파일 접근 제한 시험은 **차단됨**으로 기록한다.

## 공개 명세

[Linux Landlock 문서 v6.12](https://kernel.org/doc/html/v6.12/userspace-api/landlock.html), [최신 커널 문서](https://kernel.org/doc/html/next/userspace-api/landlock.html), [landlock_create_ruleset(2)](https://man7.org/linux/man-pages/man2/landlock_create_ruleset.2.html). ABI version 조회로 지원 범위를 확인해야 한다. ABI 2는 REFER, ABI 3은 TRUNCATE 제어를 추가한다. 기존 fd의 접근 가능성 및 처리하지 않는 access right, 네트워크/IPC 범위가 있으므로 Landlock만으로 완전한 AI sandbox를 주장하지 않는다.

## 실제 결과

| 시험 | 관측 |
| --- | --- |
| x86_64 landlock_create_ruleset(NULL,0,VERSION) | -1, errno 38 (ENOSYS) |
| parent PR_GET_NO_NEW_PRIVS | 0 |
| child 초기 PR_GET_NO_NEW_PRIVS | 0 |
| child PR_SET_NO_NEW_PRIVS=1 | 반환 0 |
| child 적용 후 조회 | 1 |
| child 종료 후 parent 재조회 | 0 |

최초 별도 child의 Landlock probe도 ENOSYS로 실패했다. 규칙 설치·restrict_self·파일 읽기/쓰기 거부 단계까지 도달하지 않았다. 현재 환경에서 syscall이 노출되지 않았다는 증거이며, 실제 호스트 kernel config나 container 차단 원인을 단정하지 않는다. no_new_privs는 exec를 통한 새 권한 획득 제한이고 파일 접근 허가 목록이 아니다.

## 재현

```python
import ctypes,os,platform,subprocess,sys
assert platform.machine()=="x86_64"  # syscall 번호는 다른 arch에 일반화하지 않음
lib=ctypes.CDLL(None,use_errno=True);lib.syscall.restype=ctypes.c_long
r=lib.syscall(444,ctypes.c_void_p(),ctypes.c_size_t(0),ctypes.c_uint(1))
e=ctypes.get_errno()
print(platform.machine(),r,e if r<0 else None)
print("parent before",lib.prctl(39,0,0,0,0))
print(subprocess.check_output([sys.executable,"-c",
    'import ctypes;l=ctypes.CDLL(None,use_errno=True);'
    'print("child before",l.prctl(39,0,0,0,0));'
    'print("set",l.prctl(38,1,0,0,0));'
    'print("child after",l.prctl(39,0,0,0,0))'],text=True))
print("parent after",lib.prctl(39,0,0,0,0))
```

## 마시멜로 적용

- privileged/full access의 임의 fallback을 만들지 않는다. 선택 기능은 unsupported 표시, 필요한 강제 격리가 불가능한 worker는 시작 거부. production에서 syscall 번호 hardcode 대신 검증된 UAPI/library 사용, arch/ABI/errno를 기록.
- preview-only 계산기처럼 외부 IO가 없는 기능과 실제 파일·네트워크·UI 접근 worker를 구분. 지원하는 ABI에 맞춰 처리할 access mask와 필요한 최소 ABI를 명시한다. 누락된 제한이 핵심 정책이면 fail closed. kernel 문서의 best-effort 예제만으로 제품의 권한 요구를 완화하지 않는다.
- 별도 제한 환경에서 실제 읽기 허용/범위 외 거부, write/truncate/rename/link, 기존 열린 fd, child/exec 상속, 권한 철회 및 descriptor 복제, IPC/display/network 경계를 검증한다. 기존 연구 08의 fd 수명 실험과 결합.
- Flatpak/다른 검증된 sandbox runtime을 선택할 경우에도 실제 권한 matrix 및 host IPC, user grant를 검증한다. 단순 UID 동일/다름 또는 no_new_privs 설정 성공을 격리 완료로 취급하지 않는다.

이번 연구는 runtime capability 탐지 및 child의 no_new_privs 경계만 검증했다. Landlock의 실제 enforcement, sandbox 또는 권한 회수 검증은 미완료다.
