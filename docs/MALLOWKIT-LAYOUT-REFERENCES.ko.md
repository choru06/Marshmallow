# 앱 배치 참고 사례

마시멜로가 참고할 것은 다른 앱의 색·모서리·아이콘이 아니라, **처음부터 보기 좋은 기본 배치**와 **사용자가 바꾸는 방법**입니다. 아래 관찰과 오른쪽의 설계 제안은 구분합니다.

| 실제 앱과 공식 자료 | 관찰한 동작 | MallowKit에 가져올 원칙 |
| --- | --- | --- |
| [Finder 도구 모음](https://support.apple.com/guide/mac-help/mchlp3011/mac) | 별도 편집 상태에서 도구를 넣고 빼며, 좁은 창에서는 나머지 도구를 접어 둡니다. | 파일 목록을 먼저 보여 줍니다. 행동은 숨겨 없애는 대신, 좁을 때 넘침 메뉴에서 다시 찾을 수 있게 합니다. 커스터마이즈는 평상시 탐색과 분리합니다. |
| [VS Code 배치](https://code.visualstudio.com/docs/configure/custom-layout) | 사이드바와 출력 같은 뷰를 옮길 수 있고, 하나 또는 전체를 기본 위치로 돌리는 명령이 있습니다. | 같은 모듈을 옮겨도 내부 데이터와 선택은 유지합니다. 복원은 해당 화면의 배치만 바꾸며 편집 중인 파일·설정값까지 초기화하지 않습니다. |
| [Obsidian 탭](https://obsidian.md/help/tabs) · [작업 공간](https://obsidian.md/help/plugins/workspaces) | 탭을 묶음 간에 이동할 수 있고, 놓을 곳을 강조합니다. 별도의 작업 공간은 배치를 저장하고 다시 불러옵니다. | 끌고 있는 모듈과 놓일 자리를 동시에 구분합니다. 마우스와 터치가 같은 방식으로 동작하며, 화면을 넓혀도 사용자의 순서는 그대로 남아야 합니다. |
| [Photoshop 작업 공간 저장](https://helpx.adobe.com/photoshop/desktop/get-started/learn-the-basics/save-custom-workspaces.html) · [복원](https://helpx.adobe.com/photoshop/desktop/get-started/learn-the-basics/restore-workspaces.html) | 패널을 조합한 배치를 이름 붙여 저장할 수 있고 기본·사용자 작업 공간을 복원할 수 있습니다. | 나중에 저장하는 배치는 색·재질·기능 권한과 분리합니다. 다만 사용자 배치를 설치 기본값으로 몰래 번갈아 덮어쓰지 않습니다. |
| [Blender 영역](https://docs.blender.org/manual/en/5.0/interface/window_system/areas.html) | 작업 영역을 분할·결합하거나 위치를 바꾸고, 하나를 일시적으로 크게 볼 수 있습니다. | 분할·도킹은 넓은 창의 고급 기능 후보입니다. 좁은 창이나 간단한 앱부터 모든 패널에 분할 손잡이를 넣지는 않습니다. |
| [Figma 탐색 패널](https://help.figma.com/hc/en-us/articles/360039831974-Explore-the-navigation-bar-and-left-sidebar) · [속성 패널](https://help.figma.com/hc/en-us/articles/360039832014-Design-prototype-and-explore-layer-properties-in-the-right-sidebar) | 작업 본문은 캔버스에 남기고, 선택한 내용에 맞는 속성만 별도 면에 표시합니다. | 앱에서 가장 중요한 영역은 기본 배치에서 넓고 읽기 쉽게 둡니다. 상세 모듈은 선택을 따라가더라도 순서나 위치 자체에 의존하지 않습니다. |

## 마시멜로의 차이

- **개발자**는 목록, 상세 보기, 검색, 작업 명령처럼 역할이 있는 실제 MallowKit 부품으로 기본 화면을 만듭니다.
- **사용자**는 배치 편집에서 블록을 원하는 위치로 직접 끌어다 놓습니다. 순서 변경용 화살표 버튼은 두지 않습니다. 놓을 수 있는 위치만 표시하고, 잘못 놓거나 취소하면 기존 배치를 지킵니다. 안정적인 ID는 위치·번역·현재 데이터와 별개이며, 좁은 폭에서는 그 순서를 한 열로 보존하고 넓은 화면에서는 역할과 남은 폭에 맞게 배치합니다.
- **작업 상태**는 부품의 자리가 아닙니다. 파일 선택, 입력 중인 값, 검색어, 열린 경로를 순서 배열에 저장하지 않습니다. 이동하고도 같은 내용과 초점이 남아야 합니다.
- **복원과 검증**: 삽입 위치 미리 보기와 기본 배치 복원은 필수입니다. 최초 용도·주요 화면·안전 동작이 편집 결과로 사라지지 않게 하고, 320·390px와 데스크톱, 130% 글자, 마우스·터치, 키보드로 편집 진입·취소 및 고대비 상태를 검사합니다.

제어센터는 **바로 가기 → 편집**에서 바로 가기를 원하는 자리에 끌어다 놓고 따로 숨기거나 복원할 수 있습니다. [실행용 템플릿](../examples/mallowkit/README.ko.md)은 그 개념을 앱의 내용 블록에 적용하는 견본입니다. 모든 기본 앱을 자유 도킹할 수 있다는 뜻은 아닙니다. 더 넓은 격자 배치와 교환 형식은 [앱 레이아웃 블록 계약](APP-LAYOUT-BLOCKS.ko.md)을 따릅니다.

배치의 우선순위와 재질을 실제 화면에서 점검할 때는 [마시멜로 화면 검토 기준](MALLOWKIT-VISUAL-REVIEW.ko.md)을 따릅니다.
