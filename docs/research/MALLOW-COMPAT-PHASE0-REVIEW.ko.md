# 공개 기술 연구 42 — 신규 Mallow Compat #18 Phase 0 소스 및 CI 비교

2026-12-04 · APP-C01–03 / CON-01 · [연구 11](APP-COMPATIBILITY-AND-INPUT.ko.md)
이번 조사 중 새로 등장한 [PR #18](https://github.com/choru06/Marshmallow/pull/18), head 9a3117e5bf6a07b007e141aa34c48a4e3a19f99b, main base 4c5c224. #18은 #17의 연구 11을 명시적으로 참조한다. 기존 작업을 다시 만들지 않고 실제 후보의 다음 구현 gate를 정리한다. #18의 파일은 정적으로 읽었고 GitHub check-runs 결과를 직접 조회했다. 원본 테스트를 별도 로컬 실행하거나 실제 엔진/앱을 실행하지 않았다.

## 고정 근거

| 파일 | blob |
| --- | --- |
| [apps/compat/core.py](https://github.com/choru06/Marshmallow/blob/9a3117e5bf6a07b007e141aa34c48a4e3a19f99b/apps/compat/core.py) | bd5e1286110cd0ab8086a08067f6e8245c540047 |
| [apps/compat/__main__.py](https://github.com/choru06/Marshmallow/blob/9a3117e5bf6a07b007e141aa34c48a4e3a19f99b/apps/compat/__main__.py) | 71c8af5155cbb2a4a99c629a3160c4998ddaeb32 |
| [apps/compat/tests/test_core.py](https://github.com/choru06/Marshmallow/blob/9a3117e5bf6a07b007e141aa34c48a4e3a19f99b/apps/compat/tests/test_core.py) | eaa766fe390e7058d48329e5e57cfba999f2bb6a |
| [docs/MALLOW-COMPAT.ko.md](https://github.com/choru06/Marshmallow/blob/9a3117e5bf6a07b007e141aa34c48a4e3a19f99b/docs/MALLOW-COMPAT.ko.md) | b4376a27caae5dc8914132b3950c03947d074e3a |

Phase 0은 7종 engine adapter의 argv plan, 명시적 run, PATH presence-only doctor, Wine prefix·파일/ID 검증, AppImage ELF/AI marker 검사, shell=False 및 root 차단이다. 12개 단위 테스트가 있고 subprocess 호출은 mock으로 검증한다. Linux native는 기존 AppLauncher. Bottles/Gamescope/Distrobox/QEMU/RDP/Box64/FEX는 발견만 가능하고 adapter 미구현.

## GitHub Actions 실제 조회

| check | #18 9a3117e | main 4c5c224 (최신 조회 run) |
| --- | --- | --- |
| compatibility-contract | [success](https://github.com/choru06/Marshmallow/actions/runs/47300832068/job/144931657830) | 해당 신규 workflow 없음 |
| services | success | success |
| everyday-tools | success | success |
| check | [failure](https://github.com/choru06/Marshmallow/actions/runs/47300832087/job/144931659378) | [failure](https://github.com/choru06/Marshmallow/actions/runs/47299914853/job/144928589918) |
| shell-components | [failure](https://github.com/choru06/Marshmallow/actions/runs/47300832087/job/144931658779) | failure |
| qml-state | [failure](https://github.com/choru06/Marshmallow/actions/runs/47300831868/job/144931658136) | failure |

이전 #17 head c05d55d에서도 check/shell-components/qml-state failure를 확인했다. 공통 check 이름의 실패가 기준 main에도 존재한다는 근거이지 정확히 동일한 assertion/원인임을 증명하지 않는다. Actions 로그/annotation 전체는 이번 비교에서 분석하지 않았다. #18 전용 성공이 전체 PR 통과나 실제 앱 호환성을 보장하지 않는다.

## 다음 구현의 주의점

| ID | 현재 소스 확인 | 연구 및 gate |
| --- | --- | --- |
| COMPAT-R01 | make_plan은 파일 resolve/stat, Wine prefix 확인 후 경로 argv 저장. CLI run은 다시 계획 생성 | UI의 plan→사용자 확인→실행 사이 파일/prefix/엔진 identity 변경을 감지하고 다시 승인. 같은 경로가 같은 내용이 아님. 기존 문서가 TOCTOU 제한을 이미 인정함. |
| COMPAT-R02 | checked_prefix는 owner·0o022·access를 확인 | 0755처럼 다른 사용자가 읽을 수 있는 prefix도 가능. 비공유 쓰기 조건을 비밀 데이터 보호/0700/sandbox와 구분. 실제 폴더 생성·이전·권한은 사용자 승인. |
| COMPAT-R03 | checked_appimage는 O_NOFOLLOW/O_NONBLOCK와 fstat 후 12-byte marker, execute는 경로로 호출 | [AppImage 명세](https://docs.appimage.org/reference/specification.html)의 header는 format hint. signer/trust, 실제 ELF/ABI/이미지 및 실행 권한은 별도. 파일 교체/권한 변화 검증. |
| COMPAT-R04 | Flatpak ID만 argv에 포함 | [Flatpak command reference](https://docs.flatpak.org/en/latest/flatpak-command-reference.html)의 app/ID/ARCH/BRANCH 및 user/system install. 동일 ID 여러 설치/branch를 catalog에서 구분. 사용자가 고른 exact ref를 보존. |
| COMPAT-R05 | execute는 os.environ.copy(), argv, subprocess.run | shell=False가 argv parsing 안전성 전체 또는 환경 격리를 증명하지 않음. engine trust/PATH, typed runtime options, environment allowlist, 실제 app lifecycle·timeout·detach를 검증. |
| COMPAT-R06 | CLI plan.public은 argv/env 공개, returncode는 invocation 결과 | 전체 사용자 경로/prefix 등을 진단 로그/AI context로 자동 전달하지 않음. 설치(msi/apk)와 launch를 명시적으로 분리하고 EXE도 installer일 수 있음을 표시. |

현재 파일 교체 결함/권한 우회가 재현된 것이 아니며 위는 #18 문서가 이미 인정한 제한을 구체적인 검증으로 연결한 내용이다. 실제 실행 경로를 강제 fd 실행 등으로 무조건 바꾸지 않는다(Wine/Waydroid 등 외부 엔진이 경로로 다시 접근). 신뢰된 위치와 대상 재검증이 불가능하면 실행을 중지하는 정책을 우선한다.

## Mallow 앱 센터와 런처 연계

기존 AppLauncher exact desktop ID, #16 MallowKit UI, #14 capability, #9 원격 desktop 및 #15 approval 경계를 유지. 동일 앱 이름은 engine/source/ref/profile namespace로 구별. preview에서 실제 operation 및 경로/engine/prefix를 명시하고 install은 별도 확인. invocation-returned와 실제 ready를 별도 상태로 표시하며 실패 시 다른 engine 자동 실행 금지. OS-level sandbox는 별도 제품이며 Wine prefix나 presence-only doctor로 표시하지 않는다.

COMPAT-T01: #18 기존 12 tests 보존, 실제 원본 offline suite와 검증된 추가 fixture 실행.
COMPAT-T02: plan 이후 파일 rename/replacement, prefix mode 및 engine path 변경 fixture. 실제 앱 실행 대신 mock runner를 먼저 사용.
COMPAT-T03: Flatpak/Steam/Waydroid 설치 인벤토리 및 source/version/permission. 사용자 환경 자동 설치 변경 없음.
COMPAT-T04: 실제 GPU/IME/창/파일 접근 및 app compatibility matrix, native/translated/container/remote를 구분.
COMPAT-T05: 전체 main 통합 후보에서 공통 실패 원인 분석 및 CI 재검증.

현재 #18은 독립 planner의 Phase 0이고 실제 호환성 제품은 아님을 유지한다. 다른 PR이나 실행 코드를 변경하지 않았다.
