# Sugar Foam — 공통 버튼의 공기층과 복원

기준: `a71d92b0f9588771014f91f1316386182dcb86b1` (2026-12-09). 독립 세션의 PressSurface 및 네이티브 MallowPressMotion은 같은 motion.js 함수를 사용한다. 새 토큰/렌더러/타이머 없이 공통 페인트 기하만 개선한다.

## 연구와 설계
- [Aerated confectionery gels, Journal of Food Process Engineering](https://doi.org/10.1111/jfpe.70156): 마시멜로는 젤라틴 망에 기포를 품은 연질 폼이다. 정확한 재료 시뮬레이션 대신 투영 면적의 작은 손실과 탄성 회복을 표현한다.
- [Apple HIG Motion](https://developer.apple.com/design/human-interface-guidelines/motion), [Material 3 Motion](https://m3.material.io/styles/motion/overview/specs): 입력에 즉시 연결되는 공간 모션, 별도의 비오버슈트 효과 트랙 및 접근성.
- 기존 [Motion & Physics](../design/MOTION.ko.md)와 Sugar Skin의 contact rim은 유지한다. 압력은 기존 clock과 curve에서 받고, 음수 release phase를 기하에도 전달한다. classic/squish의 폭을 면적/높이로 계산해 압축 시 과도한 면적 소실을 줄이고 복원 시 허리가 좁아지는 실루엣을 표현한다. 0.24는 제품 표현을 위한 무차원 계수이지 식품 실험의 물성 수치가 아니다. hover swell은 압력에 따라 사라진다.
- lift/tilt의 결과와 입력 영역, 텍스트 크기, 키보드/터치 계약 및 의미 색상, reduced motion을 변경하지 않는다. 추가 per-frame 객체, Canvas, 레이어, 애니메이션 clock 없음(기존 pose 객체 1개). 나눗셈 1회와 제한된 산술만 추가된다.

## 실제 생산 함수 수치 (hover=0)
| 상태 | 기존 X/Y | 개선 X/Y |
| --- | --- | --- |
| squish, stretch .035, pressure 1 | 1.035 / .935 | 1.052834 / .935 |
| squish, stretch .035, pressure -.2 | 1 / 1 | 0.987167 / 1.013000 |
| classic, stretch .16, pressure 1 | 1.048 / .84 | 1.144762 / .84 |

최대 classic 압축에서 투영 면적 .88032 → .9616. 복원 구간은 overshoot가 있는 레시피에만 나타난다. 평탄하거나 reduced-motion인 레시피에 인위적 반동을 추가하지 않는다.

## 검증
- 실제 원격 main JS와 수정된 전체 소스를 V8에서 실행하고 신규 테스트 본문을 동일 assertion 대역으로 실행: 기존 0/3, 수정 3/3, 123605 assertions; lift/tilt 24048 조합 동일. 이는 Node 테스트 러너 자체 실행이나 Qt 렌더링 결과가 아니다.
- `node --test tests/test_foam_press_pose.js`, `python3 -B tests/shell_components.py --require-runtime`의 motion consumer suite. 실제 버튼 press/release, 2회 클릭, 고정 입력 plane, reduced motion 회귀를 추가.
- paired evidence workflow는 base SHA와 candidate의 실제 offscreen QML fixture를 같은 런타임으로 비교한다. PNG/MP4, frameSwapped 간격과 QTest 입력 dispatch/readback을 분리한다. 실제 Wayland compositor/GPU/input-to-photon이 아니다.
- 작업 환경은 GitHub 직접 clone/DNS와 Qt runtime이 없어 실제 전체 OS 실행, 시각 리뷰, 프레임 측정을 완료하지 못했다. CI 및 evidence 확인 전 draft로 유지한다.

## Wave 5B 통합 검증

Foam의 부호 있는 압축·복원, Sugar Capsule의 둥근 외곽 전체와 접촉 끌림 제한, 비선형 스프링의 정확한 8개 LRU 캐시를 함께 적용했다. 캐시가 반환하는 배열은 호출마다 독립적이며 수치 양자화는 없다. 두 PR의 motion consumer 회귀를 모두 보존했다.

WSL Marshmallow의 Qt 6.12.1 offscreen/software에서 `motion` 81/81, `motion_consumers` 25/25 통과, QML 경고 0건. 관련 Node 회귀 전체 58/58 통과. 동일 출력 비교를 포함하는 두 벤치마크도 통과했다. 공유 WSL에서 비선형 동일·8개 반복 입력의 중앙값은 각각 1.078→0.051ms, 1.090→0.048ms(128회 묶음)였다. 고유 입력·해석해 경로도 기준 배열과 일치했다. 이는 CPU 계획 생성 측정이며 실기기 프레임 성능 측정은 아니다.

통합 후보의 실제 production fixture도 밝음/어두움 × classic/squish 4개 조합 모두 완료했다. PNG 20개·MP4 4개를 생성했고 QML 경고 JSON 4개는 모두 빈 배열이다. squish 중앙 압축 PNG에서 한글과 버튼 페인트를 직접 확인했다. 기준 checkout과의 paired 렌더는 실행하지 않았으므로 시각 비교 완료를 주장하지 않는다.
