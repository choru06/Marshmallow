# 입력 경험 통합: 물리 입력 수명주기와 제스처 샘플링 (2026-12-09)

## 비교 연구와 적용 원칙

| 환경 | 관찰한 설계 | Marshmallow 적용 |
| --- | --- | --- |
| Windows | [Touch interactions](https://learn.microsoft.com/en-us/windows/apps/develop/input/touch-interactions), [Precision touchpad](https://learn.microsoft.com/en-us/windows/apps/develop/input/touchpad-interactions): 직접 조작, 장치별 피드백 | 터치 타깃 48 논리 px 유지, 스크롤과 시스템 제스처 소유권 분리 |
| macOS | [Pointing devices](https://developer.apple.com/design/human-interface-guidelines/pointing-devices): 일관된 제스처와 포인터 | 터치패드의 같은 시각 샘플에서도 반전/정지 시 기존 모멘텀 폐기 |
| iPadOS | [Apple Pencil](https://developer.apple.com/design/human-interface-guidelines/apple-pencil-and-scribble): 호버, 압력, 기울기, 손글씨 | 펜은 실제 tool/proximity/tip/axis 이벤트를 유지하고 touch/mouse와 별도 소유권; 호버는 비활성화 가능한 시각 피드백 |
| Android | [Predictive back](https://developer.android.com/design/ui/mobile/guides/patterns/predictive-back), [Palm rejection](https://developer.android.com/develop/adaptive-apps/cookbook/stylus-palm-rejection): 미리보기와 취소, 손바닥 접촉 취소 | 실제 입력과 표현용 예측을 분리; 취소는 항상 미실행 |
| One UI | [One-handed mode](https://www.samsung.com/us/support/answer/ANS10001927/): 선택적 접근 영역 축소 | 좌우 손을 선택하는 지역별 도달성, 포커스 및 화면 좌표를 동일하게 유지하는 opt-in 기능 검토 |
| SteamOS | [Steam Input action layers](https://partner.steamgames.com/doc/features/steam_controller/action_set_layers), [Deck controller test](https://help.steampowered.com/en/faqs/view/69E3-14AF-9764-4C28): 맥락별 매핑 및 진단 | 게임패드에서 방향/확인/취소라는 의미 동작을 사용하고 UI 포커스를 재사용; 게임 중에는 데스크톱 매핑을 빼앗지 않음 |
| GNOME | [Pointer & Touch HIG](https://developer.gnome.org/hig/guidelines/pointer-touch.html): 시스템 제스처 예약과 키보드 대안 | 앱/시스템 접촉 소유권을 격리; 모든 제스처의 버튼/키보드 대안 유지 |
| KDE | [Gesture design discussion (2026-05-03)](https://blogs.kde.org/2026/05/03/gestures-in-graz-and-beyond/), [Accessibility](https://docs.kde.org/stable_kf6/en/plasma-desktop/kcontrol/kcmaccess/index.html) | 장치별 설정과 단축키를 의미 동작 수준으로 연결; 독립 세션 우선 |

이 비교는 공개 문서 기반이며 실기기 비교 벤치마크가 아니다. 기존 HIG, SwipeGesture, ViewportSwipe, 방향 포커스 및 보안 경계를 유지한다. 독창적인 통합의 핵심은 장치가 아니라 **현재 활성 입력 트랜잭션의 소유권**에 따라 이벤트를 처리하고, 다른 장치로 전환할 때 이전 트랜잭션이 남긴 모멘텀이나 접촉이 새 동작을 실행하지 않게 하는 것이다.

## 이번 변경의 실제 범위

- Native libseat pause에서 nested host recovery와 동일한 복구 경로를 호출한다. 보류 중 Overview/assist 동작을 먼저 취소하고, held 키/버튼을 해제하며 touch slot을 정리한다.
- DeviceRemoved를 공통 dispatcher에도 전달해 제거한 터치패드의 viewport swipe를 중단하고 터치 장치 제거 시 실제 접촉 수명주기를 종료한다. 현재 seat는 touch slot을 공유하므로 전체 touch stream 취소라는 보수적 동작을 선택한다. 다른 터치 장치의 동시 접촉도 취소될 수 있다.
- 같은 millisecond의 이동 이벤트는 같은 방향에서 기존에 측정된 속도를 유지하되 반전/정지에서 모멘텀을 버린다. 측정되지 않은 속도를 action threshold에 추가하지 않는다. QML 표현용 속도와 실행용 속도는 독립적이다.
- SwipeGesture에서 비유한 좌표는 취소한다. 실제 release 후에는 이미 취소된 동작을 재실행하지 않는다.

## 검증 구분 및 병합 게이트

| 검증 | 현재 상태 |
| --- | --- |
| production JS의 새 actionVelocitySample / commitDirection | V8에서 15,840개 합성 방향·거리·시간·버스트 조합 확인 |
| Node 테스트 | 회귀 테스트 파일 추가; 프로젝트 전체 Node runner는 아직 미실행 |
| Rust 순수 swipe 및 wl_touch 통합 회귀 | 동일 시각 반전/정지 및 분리 후 slot 재사용 테스트 추가; Cargo 빌드/실행은 미검증 |
| Qt Quick 이벤트/렌더링 | 미검증 |
| 물리 장치 입력 지연·정확도·접근성 | 미검증 |

다음 측정은 절대적인 품질 보장을 위한 출시 게이트이며 수치가 측정된 결과라는 의미가 아니다.

1. USB/Bluetooth mouse, precision touchpad, 60/120 Hz touchscreen, Wacom/USI pen, Xbox/DualSense/Steam controller로 같은 작업(열기, 취소, 탐색, 스크롤, 창 이동)을 각각 30회 이상 수행; 입력 장치 전환/분리/잠금/회전 포함. 성공률 및 false commit / stuck input 수를 기록.
2. 입력 이벤트→compositor 처리→실제 화면 표시의 p50/p95/p99를 장치와 refresh rate별로 측정. 카메라/광센서 실측과 synthetic dispatch 시간을 분리. 목표: 처리 경로 p95 2ms 미만, 표시 지연은 기준 브랜치보다 악화되지 않음.
3. gesture accuracy는 정/역방향, 중단, 손바닥, diagonal, jitter, slow/fast에서 confusion matrix를 기록. 취소/분리/잠금의 의도하지 않은 실행 0건을 합병 조건으로 설정.
4. 키보드/컨트롤러로 모든 핵심 셸 작업에 접근 가능한지 포커스 가시성, 포커스 탈출, 48px 타깃, RTL, reduced motion, high contrast, 스크린리더와 함께 점검.

## 별도 구현 게이트

- Native tablet-v2: tool ID, tip down/up, pressure/tilt/rotation, proximity in/out와 frame 전달을 먼저 구현·검증; 펜 hover와 손바닥의 touch 취소를 실제 장비에서 확인. QML synthetic mouse로 펜 필압을 추정하지 않는다.
- Controller adapter: libseat 정책 하의 명시적인 장치 취득, mapping/analog deadzone 및 hysteresis, repeat delay/rate, disconnect neutralization, game capture/context, shell focus graph. 전역 키 주입·입력 감청·권한 완화 없이 설계한다.
- App-facing pinch/hold/precise scrolling, 좌우 한 손 도달성 및 visual-only prediction은 각각 접근성·취소·보안 경계를 검증한 뒤 적용한다. 현재 수정이 이 기능들의 지원을 완성하는 것은 아니다.
