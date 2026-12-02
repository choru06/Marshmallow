# 두 창 나란히

작업 공간에서 **두 창 나란히**를 열고, 같은 화면·데스크톱의 창 두 개를 순서대로 누른 다음 **나란히 배치**를 누릅니다. 첫 칸은 가로 화면에서 왼쪽, 세로 화면에서 위쪽입니다. **자리 바꾸기**는 두 창을 교환하고, **1:1 · 2:1 · 1:2**는 첫 칸과 둘째 칸의 크기를 정합니다. **원래 배치로 복원**은 교환 횟수와 비율에 관계없이 처음 두 창의 위치와 크기를 복원합니다.

## 셸 연결

공용 `Windows.qml`의 진입 버튼은 셸의 `pairingVerified`가 참일 때 보입니다. 기본값은 `false`입니다. 버튼 탭에서 아래와 같이 Loader를 열고, Loader의 `onLoaded: item.refresh()`로 실제 창 목록을 읽습니다.

```qml
pairLoader.setSource(Qt.resolvedUrl("PairingPanel.qml"), {
    theme: stateModel.theme,
    capability: stateModel.pairingVerified
})
```

패널의 `busy`가 끝날 때까지 인스턴스를 유지합니다. 셸의 `theme`에서 색상과 움직임 설정을 전달하면 네 가지 팔레트, 공용 누름 효과, 16픽셀 모서리를 사용합니다. 공용 `TouchButton.qml`, `PressSurface.qml`, `SurfaceShadow.qml`, `design.js`, `icons/`는 패널과 같은 셸 트리에 둡니다. 기본 `helperPath`는 `Quickshell.shellPath("pairing/backend/pairctl.py")`이며, 다른 설정 루트에서는 배포한 헬퍼의 절대 경로를 주입합니다.

## 요청과 제약

`python3 pairing/backend/pairctl.py`에 아래 인수를 배열로 전달합니다. JSON 응답은 표준 출력 한 줄이며 `ok`가 거짓이면 한국어 `message`와 `code`를 확인합니다.

| 인수 | 의미 |
| --- | --- |
| `list [비율]` | 현재 출력·데스크톱의 실제 목록과 비율별 칸 적합성 `fits`, 배치 방향 `orientation`, 복원 여부 `canRestore`를 읽습니다. `activeIds`는 현재 살아 있는 배치 창의 화면 순서이고, `ratio`는 실제 적용 중인 비율입니다. |
| `pair UUID1 UUID2 [비율]` | 최근 목록에서 허용한 두 UUID를 각각 지정합니다. 기본 비율은 1:1입니다. |
| `swap` / `ratio 비율` | 같은 한 쌍의 자리 또는 분할 비율을 바꿉니다. |
| `restore` | 원래 프레임을 복원합니다. 살아 있는 창이 실제 좌표를 수락했는지 확인합니다. |

현재 활동·한 데스크톱의 이동·크기 조정 가능한 일반 창을 사용합니다. 다른 출력, 최대화·전체 화면·최소화, 기존 타일, 대화상자, 맞지 않는 최소·최대 크기는 사유와 함께 거부합니다. 각 탭에서 상태와 UUID를 다시 확인합니다. KWin의 작업 영역에서 예약된 패널 공간을 제외합니다. 이미 적용한 쌍의 출력 방향·활성 데스크톱이 바뀌면 원래 출력 구성으로 돌아와 복원합니다. 한 창을 닫아도 남은 창의 복구 기록은 유지합니다. **원래 배치로 복원**을 누르면 남은 창만 원위치로 돌리고, 자리 교환과 비율 변경은 두 창이 모두 있을 때만 가능합니다. 목록 조회만으로 창을 이동하지 않습니다. 두 창이 모두 닫힌 경우에 기록을 정리하며, 복원이 거절되면 기록을 보존합니다.

KWin 6 Wayland의 스크립팅·세션 D-Bus, Python 3의 dbus-python과 PyGObject(GLib)가 필요합니다. 배치 기록은 세션 런타임 폴더에만 저장하고 요청이 끝나면 일회용 KWin 스크립트를 해제합니다. 기록을 읽을 때 일반 파일 여부, 사용자 소유권, 개인 접근 권한, 크기와 UUID·좌표·비율을 확인합니다. 잘못되거나 다른 형식의 기록을 발견하면 창을 옮기지 않고, 원본을 `<기록>.bad-날짜` 이름으로 옆에 보관한 뒤 빈 기록으로 계속하며 그 사실을 알립니다. `pairctl.py --output 화면이름 list`로 패널이 있는 화면을 지정하면 포인터가 있는 활성 화면 대신 그 화면의 창을 나열하고, 이후 배치·복원은 기록된 화면 이름을 사용합니다. 분수 배율에서는 두 칸의 경계를 출력의 장치 픽셀 격자에 맞추고 반 장치 픽셀 이내의 차이를 같은 프레임으로 봅니다. D-Bus 정책 거부나 연결 끊김도 JSON 오류(`kwin`)로 답합니다. 물리 태블릿의 터치 보정, 센서 회전, 혼합 배율은 기기에서 추가 확인이 필요합니다. [KWin 스크립팅 API](https://develop.kde.org/docs/plasma/kwin/api/)

## 재현

패키지 루트에서 `python3 companion-shell/pairing/tests/virtual_kwin.py`를 실행합니다. 테스트는 개인 D-Bus·가상 KWin·임시 사용자 프로필을 직접 만들고 종료합니다. KWin 6.8.3·Qt 6.12.1의 1200×800, 800×1200, 1201×801, 801×1201 출력에서 교환·세 비율·소수점 원위치 복원, 세 번째 창 보존과 다른 출력·데스크톱 거부를 확인했습니다. 1201픽셀에서 2:1은 800+401, 1:2는 400+801이었습니다. 최소 700×700 창은 1200×800의 2:1 큰 칸에 배치한 뒤 원래 700×736 프레임으로 복원했습니다. Quickshell 0.3.2의 실제 패널에서도 1200×800과 400×800 출력에서 Qt의 합성 터치 입력으로 새로고침 → 창 두 개 선택 → 배치 → 교환 → 2:1 → 1:2 → 복원을 재현했습니다.

최근 앱에서 두 창을 고르고, 칸을 바꾸거나 한쪽을 넓히는 흐름은 제조사의 분할 화면 안내를 참고했습니다. [Galaxy Multi window](https://www.samsung.com/us/support/answer/ANS10002022/) · [Xiaomi Pad 분할](https://www.mi.com/global/support/faq/details/KA-539124/) · [HUAWEI MatePad 창 교환](https://consumer.huawei.com/au/support/content/en-gb15819220/) · [OPPO Split View](https://support.oppo.com/en/answer/?aid=2201343)

## 복구 회귀 검사

현재 변경의 자동 검증은 `python3 -B tests/test_pairing_state.py`, `node tests/test_pairing_recovery.js`, `python3 -B tests/test_pairing_panel.py`로 실행합니다. 파일 검사는 임시 런타임 폴더를 사용합니다. JavaScript는 생산 KWin 스크립트를 창 대역과 함께 실행하고, QML 검사는 생산 패널을 실제 Qt에서 로드하되 외부 Process만 대역으로 교체합니다. 한 창 종료, 잘못된 단일 창, 복구 거절, 실제 비율 동기화와 프로세스 종료 신호 순서를 검사합니다. 위의 가상 KWin 실측 기록은 기존 버전의 기록이며, 이번 변경에서 네이티브 KWin 검증을 다시 했다는 의미는 아닙니다.
