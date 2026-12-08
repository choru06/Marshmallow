# Sugar Detents — 조작의 의미를 담은 설탕 장식

기준 main `8c1df618aee53ad01af8330087ff28e29db6db86`. #1218의 실제 offscreen 전후 렌더 워크플로우는 성공(artifact 16213490068), 전체 CI에서는 기존 Island optional bool 및 Plasma task fixture 의존성 누락이 발견되었다. 이 브랜치는 #1218과 독립적으로 main에서 시작한다.

## 설계
- **Grip detent:** 기존 면적 보존 캡슐의 양쪽에 설탕 알갱이를 그린다. 실제 recognizer releaseCandidate가 있을 때만 나타나므로 hold 및 flick 만료를 따른다. 키보드/터치/실제 닫기 권한은 기존 코드 그대로다. 공간이 좁으면 장식 생략, 움직임 줄이기에서는 정적 의미 표시 유지.
- **Timer glaze:** 펼친 타이머의 경과 막대를 8 논리 px로 높이고, 실제 경과의 정확한 비례 영역에만 얇은 확산광을 둔다. 고대비/투명도 줄이기는 단색 윤곽, simple/광택 0은 장식 없음. 타이머나 시계 추가 없음. 공통 island track의 비정상 수치/작은 폭에도 안전한 수식 공유.
- **Recipe selection:** 선택과 즐겨찾기에서 Enter/Return/Space의 의미가 동일하도록 한다. 색·테두리 외 기존 체크 마크로 선택 표시를 보강하고 고정 슬롯으로 제목 재배치를 방지한다.

마시멜로 HIG의 의미를 전달하는 물성, 움직임과 효과 분리, 색만으로 상태를 나타내지 않기, 48px 조작 영역을 보존한다. 새 타이머, 셰이더, 캡처 버퍼 없음. 식품 물성의 실제 시뮬레이션은 아니다.

## 검증
- #1218의 CI 로그에서 2개 실제 실패 원인 확인. optional bool 21개 조합을 V8로 확인. 생산 fixture에 import 및 새로운 WinIdList 역할 추가.
- 신규 생산 geometry 함수가 없는 기준판에서 실패 확인, 수정본 V8 1112개 조합 통과.
- 기존 Node 테스트 및 Qt surface/island/theme_lab 회귀 확장. 실제 Qt/Wayland 및 실기기 성능은 CI/별도 실행 필요.

## 증거 수집
`tests/render_sugar_detents.py`는 동일한 fixture로 main/PR을 각각 실제 Qt에서 렌더한다. 시트의 press/drag/release는 생산 recognizer의 tracking/releaseCandidate/dismissals를 확인하며, 타이머의 실제 경과 0/50/100%와 테마 선택 및 즐겨찾기 독립성은 실제 QML 장면의 PNG로 남긴다. 별도 패스에서 QTest 입력→tracking 읽기와 frameSwapped 간격 분포, grip MP4를 수집한다. `.github/workflows/sugar-detents-evidence.yml`의 artifact를 확인하기 전에는 통과를 단정하지 않는다. 이전 #1218 artifact에서 light p95 20.4032→20.3387ms/dark 20.3765→20.3604ms였으며, 이번 변경의 측정값은 아니다.
