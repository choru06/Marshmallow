# 공개 기술 연구 11 — 앱 호환성·실행·한글 입력·스타일러스

2026-12-04 · KIT-01 / WIN-01 / CON-01 · [전략](../OS-TECHNOLOGY-STRATEGY.ko.md)
범위: 기존 AppLauncher/Kimpanel 정적 검토, 공개 desktop/Wayland/compatibility API, UTF-8/UTF-16 계산 실험. 실제 앱 실행·IME·Windows/Android 호환성 미검증.

## 1. 호환성은 앱 실행과 테마 지원을 분리한다

[AppLauncher.qml @4c5c224](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/app-launch/AppLauncher.qml)에는 native Exec 검증, D-Bus 활성화 예외, 스타일 실행 및 profile queue가 있다. [App Lab 안내](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/docs/APP-LAB.ko.md)는 Qt Widgets/GTK3 일부만 지원하며 Qt Quick/GTK4/libadwaita/Flatpak/Snap/Electron·별도 GPU 실행에 한계가 있음을 명시한다. 앱이 실행된다고 외형 적용이나 의미 기반 AI 조작까지 지원된다고 판단하면 안 된다.

| 기술/공개 근거 | 제안 |
| --- | --- |
| [Desktop Entry](https://specifications.freedesktop.org/desktop-entry/latest-single/) | Exec quoting/field codes, TryExec, NoDisplay, DBusActivatable, exact ID 및 desktop precedence. 검증된 launcher 호출 우선; shell eval 금지 |
| [MIME Applications](https://specifications.freedesktop.org/mime-apps/latest-single/) | XDG MIME 기본 앱 우선순위, 사용자 선택을 보존. 단순히 하나의 mimeapps.list만 직접 덮어쓰지 않음 |
| [OpenURI Portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.OpenURI.html) | sandboxed app의 파일/URI 열기 및 사용자 chooser. host 앱 API와 portal 선택 구분 |
| [xdg-activation-v1](https://wayland.app/protocols/xdg-activation-v1) | 사용자 input serial·seat·surface에 따른 activation token; compositor가 거절할 수 있음. 새 앱/기존 D-Bus 앱의 token 전달 경로 분리 |
| [Flatpak permissions](https://docs.flatpak.org/en/latest/sandbox-permissions.html) | sandbox 권한/portal, 앱별 설정 경로 및 runtime. 테마 일치 목적으로 home/system/session bus 전체 권한 부여 금지 |
| [Proton](https://github.com/ValveSoftware/Proton) | Steam Play용 Wine 기반 호환 도구, DXVK/VKD3D 등 번역 계층. 일반 Windows 앱은 Wine 및 전용 manager 검토, Proton을 범용 앱 엔진으로 강제하지 않음 |
| [Gamescope](https://github.com/ValveSoftware/gamescope) | embedded/nested 합성, 선택적 게임 환경 및 limiter. 전체 desktop compositor 교체를 의미하지 않음 |
| [Waydroid](https://docs.waydro.id/) | namespace 기반 Android container; kernel/그래픽/이미지 및 앱 지원 조건 별도. 모든 Android 앱/DRM/Google 서비스 호환 보장 없음 |
| [RDP #9](https://github.com/choru06/Marshmallow/pull/9) | 실제 Windows host의 앱 사용; Wine과 다른 원격 실행 모델. 네트워크·host 및 화면/입력 계약 필요 |

제안: 앱마다 native launch, activation, theme, MIME open, file grant, IME, window control, AI intent, game profile을 독립 capability로 기록한다. 실행 성공과 창 focus 성공도 구분한다. Wine prefix는 OS 보안 sandbox라고 간주하지 않는다. Windows app이 호환되지 않으면 지원되지 않음 및 실제 원격 host 사용을 제안하고 독점 DLL·앱 파일을 무단 배포하지 않는다. Proton upstream README의 기여 정책도 존중한다(LLM으로 upstream 코드 생성/기여 금지 명시). 이번 문서는 연동 설계만 다룬다.

## 2. 한글 IME: 프로토콜의 단위와 상태 경계

[zwp_text_input_v3](https://wayland.app/protocols/text-input-unstable-v3)는 UTF-8 byte offset, 주변 텍스트 최대 4000 bytes 및 pending preedit/commit/delete를 done 이벤트에 반영하는 순서를 정의한다. [Fcitx 5 Wayland 안내](https://fcitx-im.org/wiki/Using_Fcitx_5_on_Wayland)는 compositor/Qt/GTK/X11에 따라 IME 경로가 달라짐을 설명한다. [#13 kimpanel_bridge.py @362ae7a](https://github.com/choru06/Marshmallow/blob/362ae7a5dae93243fa7f9dc48c3377229df314dd/companion-shell/kimpanel_bridge.py)는 후보 목록/선택/페이지 전환 및 revision 검증을 제공한다. 이를 범용 Wayland text-input 구현이나 OSK 자체 구현으로 보지 않는다.

직접 실행한 Python offset 모델: 합성 문자열 "가A😀나"는 Unicode code point 4개, UTF-16 code unit 5개, UTF-8 11 bytes이다. 각 UTF-8 경계에서 UTF-16 cursor로 변환했다.

```python
s="가A😀나"; b=s.encode()
for i in range(len(b)+1):
    try: print(i,len(b[:i].decode().encode("utf-16-le"))//2)
    except UnicodeDecodeError: print(i,"invalid")
```

| UTF-8 byte offset | UTF-16 code unit offset |
| ---: | ---: |
| 0 | 0 |
| 3 | 1 |
| 4 | 2 |
| 8 | 4 |
| 11 | 5 |
| 1,2,5,6,7,9,10 | invalid |

Qt/JS에서 offset을 그대로 복사하면 다른 단위와 중간 surrogate를 가리킬 수 있다. code point 경계와 grapheme cluster(조합 글자·emoji sequence) 편집 단위도 다르다. 생산 Qt Quick UI는 Qt의 IME 처리를 우선 사용하고 직접 Wayland text-input을 재구현하지 않는다. 직접 protocol bridge가 필요한 부분만 단위 변환과 focus generation을 검증한다.

text-input-v3의 done serial 불일치 처리에는 별도 규칙이 있다. 불일치라고 preedit/commit을 무조건 버리지 않는다. 명세대로 변화는 적용하되 해당 text-input의 현재 상태 갱신과 pending state 전송을 조율한다. 반면 Kimpanel의 사용자 후보 선택 revision 및 AI app session의 stale guard는 별도 application contract다. 두 serial을 혼용하지 않는다.

## 3. 실제 수용 행렬

| 대상 | 필수 검증 |
| --- | --- |
| Qt Widgets / MallowKit Qt Quick | compose/commit, Enter, Backspace, Esc, cursor, focus, save/resize, 키보드/터치 |
| GTK3 / GTK4/libadwaita | toolkit별 native Wayland·XWayland 및 file chooser·theme capability |
| Chromium / Electron | 실제 backend 및 버전별 IME/분수 배율, 기존 프로세스에 새 창 요청 |
| Blender | UI 한글 입력, 단축키, canvas·pen pressure/tilt, 외부 monitor 및 HiDPI |
| Wine/게임 | 실제 앱·게임별 설치/실행, 입력, 창/전체 화면, renderer, 권한; anti-cheat 우회 제외 |
| RDP / Waydroid | 원격·container 입력, local/remote clipboard 동의, IME 및 종료 후 focus/출력 복원 |

[tablet-v2](https://wayland.app/protocols/tablet-v2)는 pressure/tilt/proximity/frame 등 tool 이벤트를 정의한다. 마시멜로는 장치 프로필 UI와 공식 libinput/compositor 설정을 연구하되 실제 앱의 brush pressure 처리에 개입하지 않는다. 글로벌 입력 감청/주입으로 IME나 tablet protocol 미지원을 해결하지 않는다.

## 4. 구현 티켓

APP-C01: Desktop Entry/DBusActivatable/MIME/OpenURI/activation을 기존 AppLauncher 테스트에 연결.
APP-C02: capability 표시와 theme fallback, app ID 충돌·중복 실행·focus 거절.
APP-C03: 앱별 실제 compatibility matrix, Wine/Gamescope/Waydroid는 선택 설치 및 미지원 사유.
IME-C01: UTF-8/UTF-16/code point/grapheme fixtures 및 한글/이모지 조합 검증.
IME-C02: #13 Kimpanel 소유권·후보 revision, 사용자 설정 보존, Qt/Fcitx5 integration.
IME-C03: 실제 장치 회전/분수 배율/외부 출력, tablet tool·RDP·XWayland 입력.

이번 실험은 offset 계산만 수행했다. Windows/Android 앱, Wayland IME, 스타일 적용 및 실제 펜 입력은 실행하지 않았다.
