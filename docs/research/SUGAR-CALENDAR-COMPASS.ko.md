# Sugar Calendar Compass — 달력의 물리적 방향과 읽기 공간
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 Left/Right는 Grid의 effectiveLayoutDirection과 무관하게 -1/+1일이므로 RTL에서 시각적으로 반대쪽으로 이동합니다. 날짜를 드러낼 때는 실제 content 좌표와 origin을 사용하고 positioner polish 후 기하를 읽습니다. 월/주 이동은 기존 civil semantics 유지. 고정 240px breakpoint 대신 실제 버튼 intrinsic widths 및 폰트 크기로 3/2/1열을 결정합니다. 기존 선택/오늘/디데이 각인 및 입력 영역 유지, 새 animation/Canvas 없음.

검증: 실제 추가 helper V8 2646 reveal 및 1980 action-layout 조합 통과, Node 및 Qt Quick 회귀 추가. Qt 실행 및 시각/CI 미검증. Qt effective direction 계약: https://doc.qt.io/qt-6/qml-qtquick-grid.html ; https://doc.qt.io/qt-6/qtquick-positioning-righttoleft.html
