# 독립 컴포지터 실행 품질과 호환성 개선

## 기준과 목표

2026-12-09에 `main`의 `8c1df618aee53ad01af8330087ff28e29db6db86`을 기준으로
`compositor/`의 입력, 팝업 권한, 렌더링 경로와 기존 PR을 검토했습니다.
이번 작업은 Smithay 0.7, Rust MSRV 1.80.1, GPL-3.0-or-later 경계를 유지하면서
일반 앱과 게임의 입력 호환성, 메뉴의 초점 소유권, 중첩 출력의 불필요한 렌더링을 개선합니다.

비교 자료는 각 프로젝트의 공식 문서와 프로토콜/API 문서입니다. 제공 기능과 필요한
검증 항목을 비교하며, 동일 장비에서 측정하지 않은 속도·전력·안정성의 우열은 매기지 않습니다.
실제 기기 비교 방법과 가중치는 [컴포지터 평가](../compositor/COMPOSITOR-EVALUATION.ko.md)를 따릅니다.

## 다른 컴포지터와 비교한 차이

| 사용자 작업 | 공식 기준 | 검토 시점 마시멜로 main | 이번 작업과 후속 범위 |
| --- | --- | --- | --- |
| 게임·3D 앱에서 포인터를 잡고 시점 이동 | [Wayland 포인터 제약 명세][constraints]와 [Smithay 0.7 API][smithay-constraints]는 위치 잠금과 영역 제한을 별도 상태로 취급합니다. | 상대 포인터 전역과 입력 라우팅은 있으나 포인터 제약은 없습니다. | 포인터 제약과 초점·표면 수명 정리를 추가합니다. 실제 중첩 호스트의 상대 입력·커서 잡기 지원은 별도로 확인합니다. |
| 메뉴를 열고 닫으면서 다른 앱의 초점 유지 | [xdg-shell 명세][xdg-shell]는 popup grab을 사용자 입력의 serial 및 부모 popup 체인과 연결합니다. | 일반 창의 이동·리사이즈 요청에는 실제 입력 검증이 있으나 popup grab 경로는 별도 검토가 필요합니다. | 같은 좌석과 올바른 부모에 대한 실제 입력을 확인하고, 잘못된 요청이 정상 grab을 바꾸지 않도록 회귀를 추가합니다. |
| 정지 화면에서 불필요한 GPU 작업·클라이언트 재그리기 줄이기 | [niri 렌더 루프][niri-redraw]는 손상이 없는 프레임도 주사율 기준으로 callback을 제한합니다. | headless에는 요청 기반 프레임 시계가 있습니다. 중첩 GLES는 버퍼 나이를 0으로 고정합니다. | 중첩 출력의 손상 추적과 스케줄링을 보완합니다. 실제 GPU·전력 개선율은 동일 장비 측정이 필요합니다. |
| 여러 모니터의 서로 다른 배율·재연결 | [niri][niri]는 혼합 DPI와 모니터별 작업 공간, 재연결 복원을 설명합니다. [Hyprland][hypr-monitors]는 출력별 배율·회전·위치·VRR을 제공합니다. | 단일 `Output`의 winit/headless 실행 경로입니다. | DRM·다중 출력 PR의 통합과 출력 제거·잠금·복귀를 포함한 실제 장비 검증이 필요합니다. |
| 터치패드·태블릿·터치 화면별 설정 | [Sway 입력 문서][sway-input]는 장치·유형별 설정, tablet tool, 출력/영역 매핑을 제공합니다. | 단일 좌석과 기본 포인터·키보드·터치 경로입니다. | libinput 장치 설정과 장치별 다중 화면 매핑(`[[input_device]] map_to_output`, 내장 패널 자동 매핑, 출력 제거 시 재매핑)은 들어왔습니다([터치·펜 입력의 출력 매핑](../COMPOSITOR.ko.md#터치펜-입력의-출력-매핑)). 보정 행렬과 출력 일부 영역 매핑은 후속 작업입니다. |
| X11 전용 앱 실행 | [niri의 Xwayland 안내][niri-xwayland]는 25.08부터 xwayland-satellite의 필요 시 실행과 재시작을 설명합니다. | 자체 Xwayland 실행 경로가 없고 자식 프로세스에서 호스트 `DISPLAY`를 제거합니다. | 별도 Xwayland 통합과 프로세스 수명·재시작·환경 변수 검증이 필요합니다. |
| 브라우저·회의 앱으로 화면 공유 | [niri 화면 공유][niri-cast]는 portal/PipeWire, 창·모니터 선택, 표준 capture 프로토콜을 제공합니다. | 자체 PNG 캡처는 있으나 자체 컴포지터의 표준 screencopy·PipeWire 경로는 없습니다. | 캡처 PR과 표준 프로토콜/portal 통합, 잠금 시 스트림 차단 및 선택 대상 수명 검증이 필요합니다. |
| HDR·ICC·정확한 색 표현 | [KWin 색 관리 설계][kwin-color]는 표면별 색 공간 변환·합성·출력 변환과 캡처의 색 처리를 설명합니다. | 현재 렌더 경로에 해당 색 관리 파이프라인이 없습니다. | SDR 기반 정확성과 장치별 출력 검증 이후 별도 설계·측정이 필요합니다. |

프로토콜 전역의 존재만으로 실제 앱 호환성이 확인되지는 않습니다. 예를 들어 상대 포인터
요청을 바인딩할 수 있어도 백엔드가 원래 상대 이동을 보내지 않으면 게임의 무한 시점 회전은
동작하지 않습니다. fractional-scale 전역도 다중 모니터 이동과 모든 배율의 시각 품질을
보증하지 않습니다. [niri의 분수 좌표 설계][niri-fractional]처럼 입력 좌표, 논리 배치,
실제 픽셀 경계를 함께 검증해야 합니다.

## 이번 변경의 동작 계약

다음 항목은 이번 변경과 회귀 검사의 기준입니다. 실행 결과와 실제 장비 확인 여부는 PR의
검증 기록을 함께 확인해야 합니다.

### 포인터 잠금과 영역 제한

- 클라이언트의 `lock_pointer`와 `confine_pointer` 요청을 처리하고 활성·해제 이벤트를
  전달합니다. 잠금 상태에서도 상대 이동은 해당 표면에 전달하며 절대 위치 이동과 구분합니다.
- 제약은 해당 표면의 유효한 입력 영역과 현재 초점·매핑 상태를 따라야 합니다. 숨겨진 창,
  다른 작업 공간, 파괴된 표면이 계속 포인터를 소유하지 않도록 합니다.
- 잠금 화면, Overview, 컴포지터 창 조작, 중첩 호스트 초점 상실 등 입력의 소유자가 바뀌는
  경계에서 제약을 정리합니다. 지속형과 한 번만 활성화되는 제약의 수명을 구분합니다.
- 비정상 좌표, 빈 영역, 영역 변경 및 subsurface 좌표를 확인합니다. 클라이언트가 제공한
  커서 위치 힌트는 입력 권한이나 화면 밖 이동을 허용하는 근거가 되지 않습니다.

영역 계산은 표면 버퍼 경계, 현재 출력 경계, 표면의 입력 영역, 제약 영역의 교집합을 사용합니다.
Wayland의 사각형 추가·제거 순서를 보존하며, 이동 선분의 **첫 이탈점**에서 멈춥니다.
목적지가 유효하더라도 중간의 구멍이나 분리된 영역을 뛰어넘지 않습니다. 반열린
오른쪽·아래 경계, 음수의 소수 좌표, 32비트 사각형 끝점과 비정상 이동 값을 처리합니다.
이동 경계 이벤트를 정렬하는 계산은 사각형 수를 n으로 할 때 O(n log n)입니다.
입력 영역과 제약 영역의 Add/Subtract 사각형 연산 합은 최대 1,024개까지 처리합니다.
영역 복제와 이동 경계 정렬 경로에 상한 검사를 적용하며, 지원 범위를 넘으면 새 제약을
활성화하지 않고 이미 활성화된 제약은 해제합니다. 이 제약 계산이 입력 이벤트마다
과도하게 복잡한 영역을 복제하거나 정렬하지 않도록 합니다.

**Super+Escape**는 포인터 제약 중 항상 사용할 수 있는 해제 키입니다. 앱의 단축키
억제 요청이나 사용자 바인딩 변경으로 이 탈출 경로를 없애지 않습니다. 지속형 제약도
같은 표면을 다시 누르거나 벗어나 돌아오기 전에는 즉시 재활성화하지 않습니다.
중첩 winit에서는 호스트 위치의 차이로 상대 이동을 전달하므로 호스트 창 경계와 가속의
영향을 받습니다. 물리 장치의 raw 상대 입력과 무한 시점 회전은 native backend에서
별도 검증해야 합니다.

영역 제한 중에는 호스트 커서를 숨기고 내부의 제한된 좌표에 커서를 합성합니다.
클라이언트가 제공한 커서 표면은 그대로 사용하며, 이름형 커서는 직접 작성한 기본 도형의
소프트웨어 커서를 캐시해서 표시합니다. 화살표·십자·텍스트·크기 변경·이동 기본형을
사용하며, 손 모양이나 대기·도움말 등 다른 모양은 제한 중 화살표로 대체합니다.
제약이 없을 때는 기존 호스트 커서 테마를 사용하고, 앱의 커서 숨김 요청은 유지합니다.
포인터 잠금 중에는 커서를 표시하지 않습니다.
커서 표면의 파괴와 모양 변경도 같은 표시 정책을 거치므로 잠금 중 호스트 커서가 다시
나타나지 않도록 합니다.

커서 위치 힌트는 표면에 커밋된 값만 취급합니다. headless에서는 클라이언트가 직접 잠금을
해제했고 같은 앱이 초점을 유지하며 새 위치가 입력 영역과 출력 안에 있을 때만 적용합니다.
중첩 winit에서는 내부 좌표만 이동하면 호스트 위치와 어긋나므로 이 선택적 힌트를
적용하지 않습니다. 실제 중첩 앱의 커서 모양과 호스트 경계 동작은 프로토콜 회귀와
별도로 확인해야 합니다.

### 팝업 입력 권한

- 요청의 좌석과 popup 부모를 실제 현재 입력과 대조합니다. serial의 숫자가 크다는
  사실이나 같은 클라이언트라는 사실만으로 다른 창의 입력을 인정하지 않습니다.
- 사용자에게 표시된 부모와 정상 중첩 popup 체인은 계속 동작해야 합니다. 키를 놓은 뒤
  도착하는 정상 메뉴 요청도 고려하면서, 사용자 입력 없이 만든 serial이나 다른 부모,
  숨겨진 창 또는 세션 잠금 전 입력을 재사용하지 않습니다.
- 거부한 요청이 현재 정상 메뉴의 키보드·포인터 grab을 해제하거나 초점을 변경하지
  않도록 실제 Wayland 클라이언트 회귀로 확인합니다.
- 부모 창을 최소화하거나 버퍼를 떼거나 역할을 파괴할 때 해당 popup의 grab과 초점을
  정리합니다. 아직 누른 마우스 버튼은 해제까지 소비해 다음 창에 짝 없는 release를
  전달하지 않습니다.
- #1191과 통합하면서 검사는 `src/handlers/popup.rs`의 `popup_grab_allowed` 한 곳에서
  수행합니다. 독점(`exclusive`) 키보드 레이어가 다른 표면의 초점을 가진 동안에는 메뉴
  grab을 거절합니다. 메뉴 grab 안에서 받은 키·클릭·터치는 하위 메뉴 권한에만 쓰이고
  다른 창의 활성화 토큰 근거로 승격하지 않습니다.

### 중첩 출력의 렌더링

- 출력이 그릴 수 있는 상태인지, 화면 내용이 변했는지, 실제 제출했는지를 구분합니다.
  렌더링할 내용이 없는 경우에도 클라이언트의 frame 요청을 무제한으로 되돌려 보내지 않습니다.
- 렌더 타깃의 버퍼 나이가 유효할 때는 손상 이력을 이용합니다. 크기·배율 변경이나
  타깃 재생성 후에는 이전 손상 이력을 그대로 재사용하지 않습니다.
- 세션 잠금의 `locked` 응답은 일반 내용이 없는 프레임을 실제 제출한 뒤에 보냅니다.
  frame callback, presentation feedback, 잠금 확인을 같은 뜻으로 취급하지 않습니다.

Smithay 0.7은 렌더 타깃을 bind한 시점에 EGL surface를 실제 current로 만들지 않습니다.
빈 GLES frame을 끝내 타깃을 current로 만든 뒤 buffer age를 조회합니다. 이 준비 단계는
픽셀을 바꾸거나 swap하지 않습니다. 드라이버가 age를 알려 주지 않거나 잠금 확인을
기다리는 경우에는 전체를 다시 그리며, 크기·배율·복귀·렌더/제출 실패 때 손상 이력을
초기화합니다. 유효한 age를 제공하는 경우에만 손상 영역을 줄이거나 무손상 draw/swap을
생략할 수 있습니다.

중첩 출력은 현재 광고하는 60 Hz를 기준으로 타이머 요청부터 실제 호스트 Redraw까지
중복 요청을 병합합니다. 실제 프레임 시작에서 다음 간격을 계산하므로 늦어진 프레임을
한꺼번에 따라잡지 않습니다. 공통 이벤트 루프의 16 ms 강제 대기를 제거하고, 기존
250 ms 유지보수 타이머는 남겨 설정 읽기 결과와 만료 상태를 처리합니다. 유휴 상태에서
이 유지보수 작업의 반영은 최대 250 ms 늦을 수 있습니다.

## 기존 PR과의 관계

다음은 조사 시점에 열려 있던 주요 개발 계열입니다. PR이 열려 있다는 사실과 해당 변경이
main에 적용됐다는 사실은 별개입니다. 일부 원본의 변경은 후속 통합 PR을 통해 main에
들어갔으므로 원본 PR 전체를 다시 합치기 전에 실제 커밋과 파일을 비교해야 합니다.

| 개발 계열 | 확인한 PR | 통합 전에 확인할 사항 |
| --- | --- | --- |
| 독립 장치 세션 | [#471][pr471] libseat/libinput → [#483][pr483] GBM → [#491][pr491] 장치 탐색 → [#502][pr502] VT 복귀 → [#511][pr511] 오래된 KMS 이벤트 정리 | 기본·native feature 빌드, 입력 장치 제거, 세션 권한 회수, VT 복귀, 단일 GPU와 출력의 제약 |
| 다중 출력 | [#535][pr535] 가상 출력 → [#549][pr549] 다중 VKMS → [#564][pr564] 물리 GBM 출력 | 출력마다 독립된 완료/잠금 상태, 창·터치 매핑, 커넥터 제거·복구. #564는 다중 출력 VT 복귀와 자동 재연결을 미지원으로 명시합니다. |
| 연속 타일링과 모션 | [#556][pr556] 연속 스트립, [#561][pr561] 터치패드 정착, [#631][pr631] 창 생명주기 페이드, [#642][pr642] 종료 스냅샷 | 현재 main의 Overview·잠금·크기 힌트·프레임 시계와 통합, GPU 메모리·프레임 지연 측정 |
| 터치 창 조작 | [#587][pr587] 터치 move/resize·스냅 | 현재 main의 터치 취소·소유권 코드와 중복 또는 충돌 여부, 세로·가로·분수 배율의 실제 터치 동작 |
| 캡처와 녹화 | [#363][pr363] 자체 캡처, [#375][pr375] 녹화, [#388][pr388] 키 승인 녹화 제어 | 잠금·인코더 정체·권한 승인·대상 소멸, 표준 capture와 portal의 연결 범위 |

이번 변경은 이 계열 전체를 병합한 것으로 보고하지 않습니다. 새 입력·렌더링 계약은
후속 native backend가 같은 상태·좌표·프레임 처리를 재사용할 때도 확인해야 합니다.

## 검증 단계와 후속 우선순위

### 이번 변경의 로컬 검증 기록

2026-12-09, Rust/Cargo 1.80.1에서 다음 세 명령을 모두
`RUSTFLAGS='-D warnings'`로 실행했습니다.

| 명령 | 결과 |
| --- | --- |
| `cargo build --locked --manifest-path compositor/Cargo.toml` | 통과 |
| `cargo test --locked --manifest-path compositor/Cargo.toml --bin marshmallow-compositor` | 기본 병렬 실행으로 **509개 통과, 실패 0개** |
| `cargo test --locked --manifest-path compositor/Cargo.toml --no-run` | 단위 및 headless 통합 테스트 대상 컴파일 통과 |

기존 466개에 새 단위·socketpair·pixman 검사 43개를 추가했습니다. 별도 프로세스 유휴
검사와 Xvfb/EGL 검사 2개도 추가했습니다. 주요 팝업 권한·중첩 grab·거절 후 늦은 commit,
포인터 영역 경계와 커서 표시 결함은 수정 전 실제 회귀 실패로 재현한 뒤 고쳤습니다.
`git diff --check`도 통과했습니다.

로컬 실행 환경에서는 pathname Unix socket을 bind할 수 없어 운영 컴포지터의 별도
프로세스 실행이 `EPERM`으로 막혔습니다. 따라서 별도 headless 실행과 실제 Xvfb/EGL
검사의 **컴파일만 확인했으며 실행 통과로 보고하지 않습니다.** socketpair 회귀에서는
실제 Wayland 요청·이벤트·포커스 전환을, pixman 회귀에서는 실제 버퍼와 커서 픽셀을
검사했습니다. 추가 중첩 검사는 아래 CI에 연결했으며 최신 실행 상태는 PR에서 확인합니다.

### 후속 완료 기준

먼저 [Compositor CI](../../.github/workflows/compositor.yml)의 `cargo build --locked`,
`cargo test --locked`, Rust 1.80.1 빌드를 확인합니다. 실제 Wayland client/server 회귀는
단순 산식 테스트와 구분하며, Xvfb/GLES 중첩 검사는 DRM·물리 GPU 검사와 구분합니다.

| 우선순위 | 다음 완료 기준 |
| --- | --- |
| 1 | 이번 포인터 제약·popup grab·중첩 손상 변경의 Rust/Wayland 회귀, 기존 잠금·터치·Overview·설정 재적용 회귀를 함께 통과 |
| 2 | Qt/GTK 메뉴와 fcitx5 한글 조합, Wayland 게임/3D 앱의 실제 상대 입력·포인터 탈출, 100%/125%/150% 배율에서의 중첩 확인 |
| 3 | 기존 native/DRM 계열을 최신 main에 통합하고 VKMS, libseat·VT, 실제 출력 hotplug, 잠금 상태의 장치 제거·복귀 확인 |
| 4 | Xwayland-satellite 또는 Smithay Xwayland 경로, portal/PipeWire 화면 공유를 독립 기능으로 완성하고 수명·복구 시험 추가 |
| 5 | 태블릿 보정·회전·장치별 설정, 접근성, 모니터별 색 관리·VRR을 실제 장치로 확대 |

성능 측정은 같은 기기·해상도·배율·주사율·드라이버·앱 작업에서 변경 전후를 교차해
반복합니다. 정지 화면 CPU, compositor·shell·daemon PSS, 프레임 시간 p95/p99,
입력 반응 지연과 전력을 별도로 기록합니다. 렌더 영역이 줄었다는 코드 근거와 실제
프레임 시간 또는 전력 절감 수치는 서로 다른 증거입니다.

[constraints]: https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/main/unstable/pointer-constraints/pointer-constraints-unstable-v1.xml
[smithay-constraints]: https://docs.rs/smithay/0.7.0/smithay/wayland/pointer_constraints/trait.PointerConstraintsHandler.html
[xdg-shell]: https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/main/stable/xdg-shell/xdg-shell.xml
[niri]: https://github.com/niri-wm/niri
[niri-redraw]: https://niri-wm.github.io/niri/Development:-Redraw-Loop.html
[niri-fractional]: https://niri-wm.github.io/niri/Development:-Fractional-Layout.html
[niri-xwayland]: https://niri-wm.github.io/niri/Xwayland.html
[niri-cast]: https://niri-wm.github.io/niri/Screencasting.html
[sway-input]: https://github.com/swaywm/sway/blob/master/sway/sway-input.5.scd
[hypr-monitors]: https://wiki.hypr.land/configuring/core/monitors/
[kwin-color]: https://github.com/KDE/kwin/blob/master/doc/color-management.md
[pr363]: https://github.com/choru06/Marshmallow/pull/363
[pr375]: https://github.com/choru06/Marshmallow/pull/375
[pr388]: https://github.com/choru06/Marshmallow/pull/388
[pr471]: https://github.com/choru06/Marshmallow/pull/471
[pr483]: https://github.com/choru06/Marshmallow/pull/483
[pr491]: https://github.com/choru06/Marshmallow/pull/491
[pr502]: https://github.com/choru06/Marshmallow/pull/502
[pr511]: https://github.com/choru06/Marshmallow/pull/511
[pr535]: https://github.com/choru06/Marshmallow/pull/535
[pr549]: https://github.com/choru06/Marshmallow/pull/549
[pr556]: https://github.com/choru06/Marshmallow/pull/556
[pr561]: https://github.com/choru06/Marshmallow/pull/561
[pr564]: https://github.com/choru06/Marshmallow/pull/564
[pr587]: https://github.com/choru06/Marshmallow/pull/587
[pr631]: https://github.com/choru06/Marshmallow/pull/631
[pr642]: https://github.com/choru06/Marshmallow/pull/642
