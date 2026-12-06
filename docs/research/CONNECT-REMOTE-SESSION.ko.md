# 공개 기술 연구 12 — Mallow Connect·원격 데스크톱 수명·기기 연동

2026-12-04 · CON-01 / R-CON-02 · [전략](../OS-TECHNOLOGY-STRATEGY.ko.md)
범위: #9 최신 head의 remote.py 정적 검토, KDE Connect/FreeRDP/Secret Service 공개 문서와 코드, 밝기 복원 모델. 실제 원격 연결이나 기기 변경 없음.

## 1. 기존 구현과 공개 기술

[#9 remote.py @103b730](https://github.com/choru06/Marshmallow/blob/103b730beb438ee4c256a0ea9532e43de7c3959a/companion-shell/remote.py)는 FreeRDP 3 SDL Wayland, dynamic-resolution, desktop DPI, RFX/AVC444, 선택적 clipboard/audio/multitouch, Secret Service 및 출력 밝기 보정을 제공하는 후보이다. stderr drain과 process 종료 처리를 이미 포함한다. RDP client를 새로 구현하지 않는다.

- [FreeRDP CLI 문서](https://github.com/FreeRDP/FreeRDP/wiki/CommandLineInterface/a26a079bf836548bf23e08046bf62ba7ff7c9b08)와 [현재 CLI 소스](https://github.com/FreeRDP/FreeRDP/blob/master/client/common/cmdline.h): 실제 대상 sdl-freerdp3 버전의 지원 옵션을 확인. 인증서 검증 모드와 stdin credential, desktop scale, dynamic resolution은 별도 설정이다.
- [Secret Service API](https://specifications.freedesktop.org/secret-service/latest/), [lookup attributes](https://specifications.freedesktop.org/secret-service/latest/lookup-attributes.html): secret과 검색 속성 분리. 속성은 평문 저장될 수 있어 비밀을 attribute/label에 넣지 않는다.
- [KDE Connect upstream README](https://github.com/KDE/kdeconnect-kde): UI-agnostic core와 D-Bus UI 구조. protocol/암호화/pairing을 다시 만들지 않고 지원되는 D-Bus 경계에서 새 UI를 추가할 수 있다.
- [KDE Connect CLI source](https://github.com/KDE/kdeconnect-kde/blob/master/cli/kdeconnect-cli.cpp): paired와 reachable은 독립 상태이며 파일 공유는 org.kde.kdeconnect.device.share의 shareUrls 등을 사용한다. 실제 version/capability와 transfer 완료 신호를 별도 검증한다.

## 2. #9 소스에서 추가 검토할 세 가지

아래는 고정 head 정적 분석이며 실제 Windows host에서 재현하거나 취약점 판정을 완료한 것이 아니다.

| ID | 관찰한 코드 | 위험/개선안 |
| --- | --- | --- |
| CON-R01 | cmd_connect는 child가 종료되지 않고 1.5초 지나면 connected 이벤트를 발행 | process 생존만으로 인증/화면 연결 완료를 입증하지 못함. 확실한 protocol-ready signal이 없으면 "클라이언트 실행 중/연결 확인 중" 표시; 버전별 신뢰할 수 있는 연결 상태 API/콜백 연구 |
| CON-R02 | 밝기 적용 성공 후 finally에서 이전 brightness를 다시 설정 | 세션 중 사용자가 바꾼 밝기나 같은 이름으로 재연결된 출력에 이전 값을 덮어쓸 수 있음. output identity/generation 및 실제 현재 밝기 확인, 사용자가 변경하면 원복하지 않음. 강제 kill/power loss에는 finally 보장 없음 |
| CON-R03 | secret_lookup/store/clear의 현재 key는 app+server+field, user와 pass가 별도 item | 동일 서버에 여러 계정을 쓰면 계정별 비밀 scope가 분리되지 않을 수 있음. profile/account/endpoint binding과 항목 저장 실패 처리 연구. 기존 win-rdp fallback은 opt-in migration, 다른 앱의 항목을 묵시 삭제하지 않는 정책 필요 |

인증서 /cert:tofu는 최초 신뢰를 허용하는 정책이므로 처음 본 fingerprint/서버 identity의 확인 절차와 이후 인증서 변경 처리에 대해 사용자에게 명확히 표시한다. 검증 오류를 /cert:ignore로 우회하지 않는다. 실제 네트워크, 패키지 버전별 CLI 옵션, 인증서 변경의 반응은 미검증이다.

## 3. 밝기 원복 산술 모델 실행

원래 90%, 세션 적용 65% 가정. 원복 전에 동일 출력 generation 및 현재값이 적용값과 같은지 확인하는 간단한 보수 모델을 4개 fixture로 실행했다.

```js
function restore(original,applied,current,sameOutput) {
    return sameOutput && current===applied ? original : null;
}
console.log(restore(90,65,65,true));   // 90
console.log(restore(90,65,45,true));   // null
console.log(restore(90,65,65,false));  // null
console.log(restore(90,65,null,true)); // null
```

| 사례 | 결과 |
| --- | --- |
| 기존 출력, 현재값 65 | 90으로 복원 후보 |
| 기존 출력, 현재값 45 | 사용자 변경 보존 |
| 출력 변경, 현재값 65 | 복원하지 않음 |
| 현재값 unknown | 복원하지 않음/안내 |

값 비교만으로는 사용자가 우연히 다시 65%를 선택한 경우나 비교 직후 변경하는 race를 해결하지 못한다. 실제 서비스의 변경 이벤트, lease/generation 및 가능하면 atomic conditional apply가 필요하다. 기존 #13의 keep-awake lease처럼 상태를 명시하고 자동 원복이 지원되지 않으면 복구 안내만 제공한다. 출력 제거/재연결, 두 세션 경쟁, 실제 밝기 범위/지원 실패, 강제 종료 후 복구 기록을 별도 검증한다.

### CON-R01 구현 보완

FreeRDP 프로세스가 1.5초간 살아 있다는 관측은 `client-running` 이벤트로 분리합니다. 이전 helper의 `connected` 이벤트 역시 동일한 미확인 상태로 해석합니다. 셸은 인증 성공 알림을 보내지 않고 원격 창에서 로그인·연결 상태를 확인하도록 안내합니다. 이후 인증 실패와 취소 및 종료는 기존 수명주기에서 처리합니다. 실제 프로토콜 준비 신호는 확보하지 못했으므로 인증 성공을 판정하지 않습니다.

### CON-R02 구현 보완

원격 연결 직전 KScreen의 출력 이름·출력 식별자와 현재 밝기를 다시 확인해 보정을 적용합니다. 종료 시 같은 이름과 식별자의 연결된 활성 출력에서 읽은 밝기가 적용값과 같을 때만 복원합니다. 사용자가 밝기를 바꿨거나 출력이 바뀌었거나 조회가 실패하면 쓰지 않습니다. 종료 조회는 KScreen만 사용하며 FreeRDP를 다시 실행하지 않습니다. 복원 결과를 기존 종료 메시지와 `brightnessRestoreStatus`로 구분합니다.

이는 비교 후 쓰기 방식의 보수적 보호입니다. 동일 식별자로 재연결되는 경우, 사용자가 같은 보정값을 다시 선택하는 경우, 확인 직후 다른 프로세스가 밝기를 바꾸는 경우, 강제 종료는 여전히 구분·보장하지 못합니다. 실제 원자적 lease나 세션 세대 추적은 별도 과제입니다.

## 4. KDE Connect 우선 Mallow Connect MVP

device list, paired, reachable, session generation, 지원 plugin 목록을 read-only 상태로 노출. 이름/주소가 아닌 device identity와 현재 pairing 상태로 작업 대상 선택. pairing/unpairing은 upstream UI 흐름 및 명시적 사용자 확인.

초기 기능: 기기 연결 상태, 배터리(실제 지원 시), 사용자 선택 파일/URL 보내기, 명시적 clipboard share. 파일/URL 및 수신 기기를 표시하고 전송 확인을 받는다. D-Bus 메서드 접수와 상대 기기의 수신 완료는 다르다. progress/completion을 확인할 수 없다면 요청 전달/미확인으로 표시한다. clipboard 동기화는 기본 off 또는 별도 opt-in; 민감 항목, RDP 세션 clipboard, AI의 읽기 권한과 분리한다. 수신 텍스트/알림/URL은 자동 실행하지 않는다. 원격 명령/입력/파일 전체 browsing은 MVP 제외.

## 5. 착수 및 검증

CON-R01: #9 연결 상태 명칭/실제 ready 신호 검토, 느린 연결·인증 실패·네트워크 손실 fixture.
CON-R02: 사용자 밝기 변경, hotplug, 다중 세션·복구 journal·종료 조건.
CON-R03: 동일 host 다계정, keyring locked/실패, legacy item 명시 이전, secret logging 금지.
CON-R04: 인증서 최초 확인/변경/거절, 실제 SDL Wayland/FreeRDP 버전 및 IME/HiDPI 검증.
CON-K01: upstream KDE Connect D-Bus read-only adapter, pairing/reachable/owner 변화.
CON-K02: 사용자 승인 공유, 수신/전송 상태, cancel/timeout/중복, 개인정보 및 잠금 상태.
CON-K03: 실제 Android/iOS/PC 조합의 제공 plugin·권한·동작 매트릭스. 기능을 모든 기기에서 보장하지 않음.

이번 연구는 #9 고정 head 정적 검토와 4개 밝기 모델 사례만 검증했다. 실제 인증·화면·기기·Secret Service·밝기 변경은 미실행이다.
