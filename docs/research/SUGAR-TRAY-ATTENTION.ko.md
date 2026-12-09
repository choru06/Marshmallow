# Sugar Tray Attention — 앱 상태의 결정과 조작 경계

기준 main `5ed64bdd450ad357ff477ae33d0d79a10ccd4a2f`. 시스템 트레이의 provider가 공급한 실제 attention 상태를 고정 28px 아이콘 슬롯의 14px 느낌표 인장으로 표현한다. 아이콘 없음/로딩/오류에는 기존 Fluent view-grid 폴백. 상태가 변해도 기존 앱 버튼, 조작 대상, 키보드 포커스와 행을 유지한다. 새 타이머·GPU 버퍼·애니메이션 없음. 기존 접근성 이름의 "확인 필요" 유지.

## 근본적 변경
- 기존 shown 갱신은 각 항목마다 rowRecords.find 및 next.some, 각 행의 itemFor도 선형 탐색. ListSync.identityRecords로 객체 identity Map/Set을 한 번 작성하고 이전 행 객체를 보존한다. 보이는 항목과 key lookup도 Set/Map을 사용. 기존 ListSync.syncKeyed의 최소 move 유지.
- 표시 범위를 벗어난 객체의 key를 폐기하고 같은 app ID의 새 객체에 전달하지 않는다. 이전 상태의 스크롤/보조 동작은 기존 검증 계약으로 차단.
- 키보드 수정키가 붙은 위/아래/Esc를 가로채지 않는다. 검색 IME 조합 보호 유지.
- 네 개 스크롤 버튼이 좁은 화면에서 2열, 더 좁으면 1열로 재배치된다. 각 48px 터치 영역 및 기존 버튼 객체·순서 보존.

## 검증
순수 identity reconciliation 테스트 두 개 6678 assertions V8 호환 실행. 10,000 객체, 중복 서비스 ID, 제거/복귀/중복/재정렬 경계. QML 회귀 2개 추가(고정 seal, 수정키, 184px 및 500px 스크롤 버튼 재배치/포커스/실행). 실제 Qt와 GPU는 아직 미검증. 이 개선은 HIG의 기존 48px 및 상태 표시 원칙을 재사용한다.

## 자체 리뷰 및 실제 증거 워크플로우
주 조작 행도 최소 48px 버튼 3개와 아이콘으로 인해 좁은 화면에서 넘칠 수 있어 4/2/1열 GridLayout으로 동일 객체를 재배치한다. 폭 분기는 레이아웃 자체의 암시 폭이 아닌 상위 viewport 폭을 사용한다. paired CI는 기준/후보의 실제 정상·attention·상세/좁은 화면 PNG, 영상, 12회 실제 클릭/모드 및 frameSwapped, 실제 keyboard scroll과 조작 영역 좌표를 수집한다. 명시적 URI marker와 독립 ID를 사용한다. 아직 CI 실행 전.

## 2026-12-09 실제 CI 후속
Native job 147989453861의 TrayCollection 전체 14개 항목(init/cleanup 포함) 통과, 새 attention/modified key와 좁은 화면 두 regression 모두 실제 Qt에서 성공. runtime integration 48211751367 성공. paired job 147989452724는 baseline의 QObject.findChild가 Repeater 시각 delegate를 찾지 못해 중단; Qt는 visual parent와 QObject parent를 별개로 관리한다(https://doc.qt.io/qt-6/qtquick-visualcanvas-visualparent.html). 시각 childItems 탐색, 중복/비활성 거부 및 실패 이름 목록, QML warning JSON, 후보의 48px/viewport 검증 추가. 원래 실패의 정확한 하위 원인(null/disabled)은 이전 로그에 분리 기록되지 않았으므로 가설이며 재실행에서 확인한다. 다른 suite compile 오류와 설치 목록은 #1416로 별도 수정. 전체 suite 95/96 pass로 tray 자체는 통과했으나 전체 green 아님.

## Wave 5B 통합 검증

객체 identity 인덱스와 순서 유지 갱신의 빠른 경로를 함께 적용했다. 상태만 바뀌면 Map 생성 없이 종료하고, 기존 순서를 유지하는 삽입·제거에서는 LIS·위치 Map·배열 이동·앵커 탐색을 생략한다. 실제 행 객체와 최소 이동 계약은 유지한다.

WSL Marshmallow의 Qt 6.12.1 offscreen/software에서 `tray_collection` 14/14, `list_sync` 6/6 통과, QML 경고 0건. 관련 Node 회귀 전체 58/58 통과. 동일 패치 출력을 확인하는 벤치마크 중앙값은 unchanged 13.107→4.180ms, ordered insert/delete 33.567→9.180ms, interleaved 52.284→7.944ms(각 벤치마크의 묶음 단위)였다. 공유 환경 CPU 측정이므로 실제 세션 프레임 성능으로 해석하지 않는다.

실제 두 행 fixture 실행에서 접힌 행도 동일한 scroll control/layout 이름을 보유함을 확인했다. 중복 거부 정책은 유지하면서, 유일한 `trayActivate-first`의 시각 부모 행을 기준으로 스크롤 대상을 좁혀 찾는다. 중복 이름을 가진 다른 행을 포함한 회귀도 추가했다.

수정 후 통합 후보의 밝음/어두움 두 fixture 모두 완료했다. PNG 8개·MP4 2개, 모드별 frameSwapped 간격 72개를 기록했고 QML 경고 JSON 두 개는 모두 빈 배열이다. 184px 폭의 48px 이상 조작 영역과 키보드 스크롤을 실제 fixture에서 검사하고 좁은 상세 화면 PNG도 직접 확인했다. 기준 checkout과의 paired 렌더는 미실행이다.
