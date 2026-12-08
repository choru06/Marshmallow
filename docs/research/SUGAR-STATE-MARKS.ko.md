# Sugar State Marks — 상태에 의미를 담은 설탕 결정

기준 main `8c1df618aee53ad01af8330087ff28e29db6db86`. #1218, #1248, #1277과 독립적이다. #1230의 보드 배치 변경, #1223의 장치 조절 경합, #1208/#1278의 그래픽 정책 변경을 수정하지 않는다.

## 개선
- 공통 Segmented: 이동하는 탄성 선택 캡슐이 중간 선택지를 지나가도 실제 선택만 고정 알갱이로 표시한다. Return/키패드 Enter의 명시적 activation, 좁은 텍스트의 겹침 방지, reduceTransparency 윤곽, invalid count/width 및 wrap 입력 방어. 기존 Tab/화살표/포커스·접근성 계약 유지.
- 습관 카드: 저장된/저장 예정 수치의 간격에 + 또는 −를 음각처럼 표시한다. 색만으로 증가/감소를 구분하지 않는다. 폭이 좁으면 장식 생략, 실패 시 실제 저장값으로 복귀, RTL 위치 대칭. 비교 분모 하나, 새 타이머 없음.
- 달력: 오늘 밑줄과 목표일 설탕 결정을 별개로 유지. 공유 clock tick의 날짜 문자열을 한 번 계산해 42개 셀이 재사용하며 오늘이 바뀔 때만 문자열 변경. 달력 날짜/선택/스크롤 계약 유지.
- 배터리: 기존 26×18 슬롯에서 플러그가 없는 저전력 상태를 점(주의)과 느낌표(위급)로 구분한다. 실제 런타임·백분율 경고 판정 사용, 충전/외부전원은 기존 plug, 실제 배터리 수치 변화 없음.

## 기준
[Marshmallow HIG](../DESIGN.ko.md), [WCAG 2.2의 색상 단독 사용 금지/비텍스트 대비](https://www.w3.org/TR/WCAG22/#use-of-color), [Qt effectiveLayoutDirection](https://doc.qt.io/qt-6/qtquick-positioning-righttoleft.html) 및 [Qt Accessible](https://doc.qt.io/qt-6/qml-qtquick-accessible.html)를 참고한다. 새 GPU 버퍼/셰이더/타이머가 없고 장식은 별도 조작 대상이 아니다. WCAG 적합성 전체를 인증한 것은 아니다.

## 검증
기존 SegmentGeometry에 NaN count를 넣으면 비정상 좌표가 나오는 RED 확인. 원격 원본에서 추출한 JS 테스트 본문과 신규 habit 테스트를 V8 호환 assertion으로 실행: 5개, 468,206 assertions. 실제 Node/Qt/Wayland/실기기 결과는 별도 확인 필요. QML 회귀 4개 영역 추가.
