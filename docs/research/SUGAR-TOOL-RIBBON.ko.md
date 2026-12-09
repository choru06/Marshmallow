# Sugar Tool Ribbon — 실제 읽기 폭의 도구 탭
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 14개 도구 탭은 고정 56px 최소 폭을 사용하며 긴 이름/큰 글꼴은 잘릴 수 있고 좌우 키는 물리적 RTL 방향과 반대였습니다. 실제 FontMetrics로 각각의 읽기 폭(최소 56px, label + 기존 28px inset)을 예약하고 여유 폭만 균등 분배합니다. 글꼴 확대 시 높이도 늘림. tab row의 실제 effectiveLayoutDirection과 contentItem 좌표/원점으로 탐색 및 reveal. Home/End는 기존 논리 순서 유지. viewport보다 넓은 탭은 왼쪽부터 보여 주는 절충, 기존 accessible name은 전체 문구. 새 renderer/clock 없음. 기존 페이지 및 focus 계약 유지.
검증: 실제 후보 QML 함수 V8 120 폭, 68 방향, 4410 reveal 조합 통과. Node/Qt Quick live font·RTL 입력 회귀 추가. Qt/CI/시각 검증 전 Draft.
