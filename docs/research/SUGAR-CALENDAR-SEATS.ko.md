# Sugar Calendar Seats — 큰 글자와 폭 변경에서 날짜 액션의 안정된 배치

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. [실제 CI](https://github.com/choru06/Marshmallow/actions/runs/48297535075/job/148280802880)의 달력 live text scale 회귀에서 copy 버튼이 selection row 오른쪽을 벗어났다. 기존 GridLayout은 columns와 개별 Layout.row/column을 별도 binding으로 바꾸며 이전 슬롯이 polish까지 남을 수 있다.

한 번의 수평 plan으로 읽기/오늘/복사의 현재 폭과 좌표를 계산하고 별도의 수직 plan은 실제 줄바꿈된 높이만 읽는다. stable controls를 이동시켜 키보드 focus와 접근성 유지. 3/2/1 열·RTL, ≥48px를 실제 가용 폭이 허용할 때 유지; 48px 미만은 불가능한 면적에서 paint를 제한한다. 타이머/애니메이션/노드 증가 없음.

V8 기존/신규 실제 JS 테스트 본문 3/4→4/4, 56867 assertions. 실제 Qt 회귀는 글자 배율·폭·RTL 전환의 즉시 bounds 및 복사 focus 유지까지 확대. Qt 재실행 필요.