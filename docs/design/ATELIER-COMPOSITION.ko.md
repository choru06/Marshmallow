# Atelier composition — 재료를 선택하는 운영 환경

2026-12-09 · 디자인 결정 기록

## 조사와 재해석

- [Apple HIG Materials](https://developer.apple.com/design/human-interface-guidelines/materials): 콘텐츠 위의 재질은 계층을 설명하고 투명도 감소와 대비 증가에 반응해야 한다. Marshmallow는 유리를 복제하지 않고 우유빛·보송한 확산·젤리의 가장자리 광택을 기존 MaterialSurface로 유지한다.
- [Google Material 3 Expressive 연구](https://design.google/library/expressive-material-design-google-research): 색·형태·크기·움직임·그룹화의 표현력이 중요하다. 여기서는 레시피의 형태와 색을 따로 선택하고 기존 모션 엔진을 독립적으로 유지한다.
- [Fluent 2 tokens](https://fluent2.microsoft.design/design-tokens/): 원시 값과 시맨틱 역할을 분리한다. 기존 토큰과 색상 해석기를 단일 출처로 유지하고 갤러리용 별도 팔레트를 만들지 않는다.
- [DTCG 2025.10](https://www.w3.org/community/reports/design-tokens/CG-FINAL-format-20251028/): 토큰 별칭은 의미와 참조를 분리한다. 호환 색 모드/모서리 별칭은 같은 패치에 넣는다. DTCG 포맷 준수를 주장하는 것은 아니다.
- [WCAG2ICT](https://www.w3.org/TR/2025/NOTE-wcag2ict-22-20251211/): 데스크톱 소프트웨어의 대비/포커스에 적용할 기준. 실제 렌더 대비 검증은 별도로 필요하다.

## 디자인 결정

갤러리는 완성된 스타일뿐 아니라 재료를 제공한다. 전체 적용은 하위 호환하며, 부분 적용은 다른 축과 개인 선택을 보존한다. 형태/색상/재질/마감/눌림 색은 서로 겹치지 않는 키 집합이다. 기존 부위별 재질을 유지해야 패널은 보송하게, 독은 도자기처럼, 조작 표면은 젤리처럼 구성할 수 있다. 움직임, 위젯, 배치는 기존 독립 편집기에서 조합한다. 마감은 최대 2개의 효과라는 기존 예산을 유지한다. 좁은 화면의 카드는 열 수를 줄여 제목과 48px 즐겨찾기 버튼의 공간을 확보한다.

카드와 실제 적용은 동일한 recipePatch를 사용한다. 프리뷰에는 렌더링 관련 설정만 전달하며 접근성·전력 정책을 보존한다. 카드의 적용 범위는 로컬 탐색 상태이며 저장 스키마의 변경이 아니다. 부분 적용에서 동일 값은 쓰기/undo 갱신을 생략한다.

## 검증과 한계

- Node: `node --test tests/test_recipe_ingredients.js tests/test_theme_catalog.js` 및 전체 JS 회귀.
- Qt: `python3 -B tests/shell_components.py --require-runtime --suite theme_lab` (기존 실행기에서 전체 테스트도 실행). 실제 MaterialSurface 견본의 전후 픽셀 변화, 카드/라이브 색상 일치, 키보드로 선택, 미변경 시 쓰기 없음, undo를 검증하는 테스트를 추가한다.
- 기기 수준: 실제 Wayland 출력의 밝음/어두움/고대비/투명도 감소, 다양한 배경, 1x/2x 스케일, 프레임 타이밍과 CPU/GPU 비용을 비교해야 한다.
- 이번 변경은 모든 앱에 대한 재디자인이나 임의 코드/아이콘 패키지 로더가 아니다. 기존 셸의 갤러리 조합 경계를 확장한다. 로컬 Qt 및 실제 Wayland 렌더 결과가 없는 상태에서 전체 OS의 시각 품질 또는 성능을 보증하지 않는다.

부위별 재질을 직접 빌리는 작업은 material 범위의 target으로 모델링한다. 전체 기본과 달리 해당 역할의 ID만 바꾸며 전역 강도는 유지한다. 선택 범위가 제공하는 키는 미리보기 캐시 키에서 제외하고, 선택 역할의 기존 값도 제외한다. 다른 역할과 접근성·전력 정책은 키에 남긴다. 이렇게 편집 중인 값이 카드에 실제로 영향을 줄 때만 미리보기를 갱신한다.

추가 검증: `tests/render_atelier.py`와 `atelier-evidence` PR workflow는 동일한 기준 설정에서 밝은 넓은 화면·어두운 좁은 화면·고대비 화면의 baseline/candidate PNG 및 20회 공통 광택 편집의 p50/p95/p99를 저장한다. 비교는 동일한 Qt 오프스크린 소프트웨어 환경에서 진행하며 캡처 포함 시간은 GPU 프레임 시간이 아니다. 조합 대비 테스트는 24×24 색/재질 조합을 두 밝기와 두 대비 정책에서 검사한다.

## 저장 프로필의 조합과 되돌리기

[DTCG 2025.10](https://www.designtokens.org/tr/2025.10/format/)의 그룹/별칭 분리, [Material 3 Adaptive](https://developer.android.com/codelabs/adaptive-material-guidance)의 가용 폭 대응, [Apple HIG Accessibility](https://developer.apple.com/design/human-interface-guidelines/accessibility)의 사용자 접근성 선택을 반영한다. 전체 꾸밈에서 보호 정책을 제외한 집합을 외형·모션·배치·글꼴·생활 도구로 분할한다. 버전 1 부분 JSON 계약을 재사용하며 문서를 모두 검증한 뒤 범위를 선택한다. 되돌리기는 실제 변경 키의 전후 값만 기록하고 아직 적용 당시 값과 같은 그룹을 복원한다. 색상 모드/모서리 별칭, 위젯 순서/선택은 원자 그룹이다. 저장 실패 시 직전 기록을 보존한다. 새 적용을 저장하는 동안 다른 프로필 교체를 받지 않는다. Qt 키보드·실패 회귀 및 JS 조합/충돌/비공개 키 테스트를 추가했다.

## 조합판: 미리 합성하고 한 번에 저장

기존 직접 적용은 빠른 탐색을 위해 유지한다. 조합판은 appearance-only base/values를 보유하고 최초 수정된 그룹의 기준만 남긴다. 각 부위 재질은 독립된 변경이며 다른 역할을 최신 설정에서 합성한다. 호환 별칭은 원자 그룹이다. 미리보기와 최종 패치는 같은 draftPlan을 사용하며 다른 편집과 충돌할 경우 명시적 rebase가 필요하다. 조합판의 편집·취소는 설정 쓰기를 만들지 않는다. 최종 적용만 Config의 기존 원자 저장/테마 되돌리기 경계를 통과하고 저장 실패 시 초안은 유지된다. 새 QML 및 JS 회귀로 단일 쓰기·취소·저장 실패·역할 충돌을 검증한다.

## 렌더링 경계와 네이티브 앱의 갱신 비용

프로필 및 조합판의 충돌 단위를 색상 모드/팔레트/강조색/바탕색과 눌림 색 모드/색상으로 함께 묶어 이후 사용자가 변경한 색 설정이 숨겨지지 않도록 한다. 갤러리에는 렌더러에 필요한 안정적인 scalar key만 전달하고 전체 레시피 일치는 한 번 계산한다. 기존 QML 증거 workflow의 후보 시나리오는 실제 조합판을 열어 부위 재질을 스테이징하고 적용한다.

MallowKit host는 설정 파일의 개인 데이터가 바뀌어도 매번 색상·모션·글꼴을 해석했다. 검증된 공개 preference projection과 밝기/전원/시스템 글꼴/활성 팔레트 및 디자인 파일의 identity가 같으면 스냅샷 재해석을 건너뛴다. 파일 교체, 스케줄 변화, 배터리 단순화, 사용자 글꼴 변경은 유지하고 오류나 누락된 리소스에서는 캐시를 사용하지 않는다. `test_native_theme_reload.py`의 순수 Python 검증과 `test_qml.py`의 30회 개인 설정 변경(재해석 0회 기대) 및 실제 소재 전환 회귀를 추가했다. 스냅샷 호출 횟수와 실기기 프레임 시간은 구분한다.
