# Sugar Seal Nest — 읽기 영역을 침범하지 않는 선택 각인

기준 main `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. ToolChoice의 기존 stamp 표시 조건은 실제 option content area가 아니라 전체 row 폭으로 결정하고, 80px 미만은 reserve가 0이었다. 큰 글꼴의 stamp가 글자 위로 겹치거나 충분한 글자 폭을 제거할 수 있다.

실제 availableWidth와 폰트 크기에 맞춘 동일 선택 슬롯을 모든 행에 예약한다. 정상 화면에서는 trailing stamp를 유지, 좁은 폭이나 큰 글꼴에서는 전용 하단 밴드로 이동, 극소 영역에서만 장식 생략(Accessible.selected 보존). RTL에서도 선택과 읽기 영역은 대칭이며 선택 변경으로 높이가 변하지 않는다. 기존 popup 크기·스크롤·키보드·IME/모델 계약 유지. chevron의 hidden/minimized 종료도 정리한다. 새 animation clock/Canvas/shader 없음.

검증: 원격 생산 함수 V8 RED 1 → GREEN 1 / 35956 assertions. 실제 Qt tool_controls regression 및 기존 paired evidence의 compact/RTL 실제 PNG와 geometry readback 추가. CI/Qt 및 화면은 아직 미확인.
