# Sugar Skin — 접촉 방향이 있는 설탕막

## 선택과 근거
- 기준 main `a08aff8c89a49d6f3b32bedcd9af5fde776737ac`. 기존 저장소의 `art/Touch-QuickSettings.png` 실제 QML 기준 캡처를 검토했다. 정적인 색과 둥근 실루엣은 이미 정립되어 있다. 화면 전체를 다시 꾸미기보다 가장 자주 쓰는 공통 PressSurface에 손끝의 위치를 읽을 수 있는 재질 피드백을 추가한다.
- #1033은 press/hover/색상 writer와 취소/숨김/접근성 경계, #1015는 슬라이더, 열린 #901은 native MallowKit을 다룬다. 해당 기능을 복제하지 않고 기존 shell PointerPull의 정규화된 접촉과 PressSurface 압력/hover track을 활용한다.
- [Aerated confectionery gels (2025)](https://doi.org/10.1111/jfpe.70156): 공기층과 젤의 점탄성, 압축·복원. [Apple Motion HIG](https://developer.apple.com/design/human-interface-guidelines/motion): 제스처와 기대에 맞는 물리적 피드백. [Meet Liquid Glass](https://developer.apple.com/videos/play/wwdc2025/219/): 재질 자체가 상호작용을 표현하는 광학적 피드백. [Material 3 Motion](https://m3.material.io/styles/motion/overview): 공간 움직임과 효과 분리. 유리의 굴절 대신 부드러운 확산광과 눌린 설탕막으로 해석한다. 식품의 실측 물성값을 UI에 그대로 대입한 시뮬레이션은 아니다.

## 구현
중앙 접촉은 기존 상단 눌림 음영·하단 밝은 립을 그대로 유지한다. 왼쪽/오른쪽 가장자리를 누르면 눌린 쪽은 어두워지고 반대쪽은 밝아진다. 아래쪽을 누르면 상하의 광택/음영 예산을 최대 80% 교환한다. 방향의 크기는 smoothstep으로 매끄럽게 보간하며 좌우 대칭이다. 광택/질감 강도와 기존 압력/hover 값만 사용한다. 접촉점은 기존 PointerPull이 정규화·고정한 위치, 키보드에는 중앙 fallback이다. 손가락을 이동해도 광원 반응의 원점을 유지하고 복귀 시 기존 압력 track과 함께 사라진다.
- 두 개의 서로 직교하는 네이티브 rounded gradient(기존 세로 + 조건부 가로); 각각 가장자리 최대 6 논리 px/16%, 중앙 투명. 측면 알파 상한 light 0.26/shade 0.24. 새 타이머·Canvas·셰이더·버퍼 캡처/레이아웃 변동 없음. 측면은 평상시 보이지 않는다.
- 의미 색/포커스/고대비/단순 그래픽/투명도 줄이기/모션 줄이기/숨김·비활성 정책을 기존 rim에서 상속한다. 클릭·터치·키보드·scroll lock·hit rectangle는 수정하지 않는다.
- 상하 조명 예산 보존과 좌우 대칭을 검증한다. 화면 물리 조명 시뮬레이션이 아니라 bounded paint model이다.

## 검증
`node --test tests/test_contact_rim.js tests/test_pointer_pull_logic.js`
`python3 -B tests/shell_components.py --require-runtime --suite motion_consumers --suite material_paint --suite pointer_pull`

로컬 작업 환경에서 직접 Git 복제(DNS), Qt/Quickshell/Wayland 런타임을 사용할 수 없다. 기준 이미지는 저장소의 과거 실제 렌더이며 새 실행 결과가 아니다. 이 PR을 병합하기 전 동일 설정/기기에서 main과 PR을 각각 실행해 일반 버튼을 왼쪽·중앙·오른쪽·아래에서 누른 정지 화면 및 실제 release 영상, 라이트/다크, 고대비, simple, reduceTransparency, reducedMotion, 빠른 재누름·스크롤 취소를 비교한다. Qt Quick Profiler에서 동일한 100회 press/release 시나리오의 frame interval p50/p95/p99, texture upload/paint 수 및 입력→pressed 이벤트 지연을 기록한다. 60Hz 예산 16.67ms, 120Hz 8.33ms; 입력→photon은 별도 고속 카메라/장비가 필요하다. 수식 테스트는 실제 frame time·input-to-photon 측정이 아니다.

## 자동 전후 기록
별도 path-filtered PR CI에서 동일한 `tests/render_sugar_skin.py`를 base SHA와 PR merge checkout에 실행한다. 실제 TouchButton/Config를 테스트 서비스로 렌더링하며, 라이트/다크 각각 rest 및 좌·중앙·우·하단 PNG, 실제 렌더 프레임 MP4, 24회 QTest dispatch+down readback 및 frameSwapped 간격 JSON을 artifact로 보관한다. 캡처와 시간 측정은 별도 패스이며 callback 부족은 incomplete로 표시한다. 이 자동 fixture는 독립 Wayland 세션이나 실기기 GPU 측정을 대체하지 않는다. 로컬 Node v22.16.0에서 원격 blob SHA와 일치하는 4개 파일로 신규/기존 JS 회귀 6/6 통과했다.
