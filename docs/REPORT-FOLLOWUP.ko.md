# 기술 리포트 후속: Wayland·재질·태블릿

## 이번 변경과 경계

- 블러는 컴포지터 이름이나 설치 버전이 아니라 ext_background_effect_manager_v1의 blur capability 비트로 판정한다. 미지원, 연결 종료, 잘못된 메시지에는 불투명 폴백을 적용한다. 전역 객체가 제거되면 이미 광고된 다른 관리자에 재바인딩한다.
- 재질은 기존 Canvas 경로를 유지한다. 얇거나 축소 중인 표면의 잘못된 윤곽을 건너뛰고, 그림자의 캐시된 크기·반경·패딩을 동일 좌표계로 유지한다. 소프트웨어 렌더러에 GPU 셰이더를 강제하지 않는다.
- SVG 공통 스퀘어클 생성기는 유한한 비음수 반경만 허용한다. Aurorae v2의 앱 본문 클리핑 한계는 그대로이며, SVG 블러 마스크를 앱 전체의 클리핑 마스크라고 간주하지 않는다.

## 다음 단계의 구현 계약

| 영역 | 구현 및 검증 조건 |
| --- | --- |
| 입력 영역 | 기존 144×48 논리 px 독 호출부와 Region 기반 입력 통과를 유지. 최대화 앱, 100/125/150% 배율, 화면 회전에서 실측. Xor/차집합은 실제 창 입력 영역의 합성과 비교 후 적용. |
| 멀티 컴포지터 | ext-foreign-toplevel-list는 목록만 제공. 활성화/닫기 등은 wlr 또는 컴포지터 IPC의 실제 지원 여부로 따로 노출. Niri는 요청 소켓과 이벤트 소켓을 분리하고 Wayfire는 리틀엔디안 길이 프레임의 최대 길이 및 부분 읽기를 검증. |
| GPU 재질 | Qt 6 ShaderEffect용 qsb는 오프라인 컴파일하고 셰이더 없는 런타임에서도 Canvas가 동작해야 한다. 실제 바탕 굴절을 흉내 낸 색상 효과와 컴포지터 블러를 구별. |
| 창 장식 | KDecoration3 플러그인은 별도 실험으로 분리하고 CSD, 최대화, 분수 배율, 비활성 창을 검증. |
| 관성 모션 | PR #11의 제스처 스프링 작업과 중복하지 않는다. 위치·크기와 색·불투명도에 서로 다른 감쇠 정책을 적용하고 움직임 줄이기에서도 입력을 보존. |
| 원격 데스크톱 | PR #9의 RDP 작업과 중복하지 않는다. dynamic-resolution과 smart-sizing 조합을 검증하고 SDL Wayland 125/150%에서 우측·하단 여백 및 연결 종료 후 화면 복원을 확인. |

## 한글 입력: Plasma Wayland

1. Plasma 시스템 설정의 가상 키보드 항목에서 Fcitx 5를 선택하고 세션에 맞는 설정인지 확인한다.
2. GTK_IM_MODULE 및 QT_IM_MODULE을 전역으로 강제하지 않는다. 기존 앱별 환경값을 일괄 삭제하거나 세션 설정을 덮어쓰지 않는다.
3. Chromium/Electron은 앱 버전에 맞는 Wayland IME 지원을 확인한다. 셸 검색·메모에서 한글 조합 중 Enter, Backspace, 후보 선택, 화면 회전과 패널 닫기를 시험한다.
4. 별도 OSK를 붙일 때에는 입력기 슬롯을 경쟁해서 점유하지 않도록 설계한다. /dev/uinput 사용은 별도의 권한·보안 검토 없이 설치기에 추가하지 않는다.

## 후속 안정화

- KWin 창 상태 스트림은 잘못된 보고서, 종료된 헬퍼의 지연 출력 및 컴포지터 교체 시 이전 최대화/전체 화면 상태를 무효화한다. 창 상태 보고가 늦어지면 재로드하고, 프로세스 재시작 간격은 최대 30초로 제한한다.
- 기기 상태의 선택적 목록은 누락과 잘못된 null을 구분하고, 테스트는 Python QVariant 변환 대신 실제 브리지와 동일한 JSON 경계를 통과한다.
- 방해 금지 설정은 정확한 날짜 필드를 검사하며 실패한 설정 읽기는 꺼짐이 아닌 미확인으로 표시한다.
- 설정 슬라이더는 프로그램에 의한 값 동기화와 실제 입력을 분리한다. 비활성화된 조작에서 늦은 릴리스가 저장을 유발하지 않도록 한다.

## 검증

- `python3 -B tests/test_system_surfaces.py`: 가짜 Wayland 스트림을 사용한 프로토콜 분할·중복·제거·오류 검사 및 SVG 입력 경계 검사.
- `python3 -B tests/shell_components.py --require-runtime`: Qt Quick 재질 캐시 및 블러 프로세스 상태 회귀 검사 포함.
- 실제 Wayland 컴포지터·태블릿·RDP 세션 테스트는 위 단위 검사와 별도로 수행한다.

참고: [Wayland background effect](https://wayland.app/protocols/ext-background-effect-v1), [Quickshell PanelWindow](https://quickshell.org/docs/types/Quickshell/PanelWindow), [Qt ShaderEffect](https://doc.qt.io/qt-6/qml-qtquick-shadereffect.html), [Fcitx 5 Wayland](https://fcitx-im.org/wiki/Using_Fcitx_5_on_Wayland), [FreeRDP #10689](https://github.com/FreeRDP/FreeRDP/issues/10689).

## 추가 안정성 보강

- App Lab IPC: 요청 토큰과 JSON 직렬화 가능 여부를 실행 전에 검증하여 잘못된 요청이 전송 큐를 잠그지 않도록 한다.
- 아이콘 인덱스: `index.theme`과 desktop 파일을 공통 크기 제한·일반 파일 검사로 읽는다. FIFO나 손상된 인덱스가 앱 아이콘 탐색을 정지시키지 않도록 다음 정상 인덱스 또는 기본 디렉터리 구조를 사용한다.
- 포커스 스크롤: 확대 및 회전된 컨트롤의 실제 렌더링 사각형을 기준으로 가시성을 판정한다. 입력 이벤트를 가로채거나 IME 조합을 강제 종료하지 않는다.
- 재질: 리사이즈로 지연된 Canvas의 반경도 해당 캐시 크기와 함께 갱신한다. 최종 크기·반경을 회귀 검사한다.
