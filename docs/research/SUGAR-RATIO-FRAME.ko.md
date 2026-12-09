# Sugar Ratio Frame — 정확한 픽셀 축척
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 비율 도구가 가로/세로/배율/맞춤/자르기 계산 결과의 실제 기하학을 전달한다.

- 원본과 결과(맞춤의 최대 영역 포함)를 같은 축척으로 비교. 자르기는 동일 좌표계로 정확한 left/top 및 홀수 픽셀을 보존. 시각적으로 표현 불가능한 3px 미만 도형은 수치 대체, 픽셀을 부풀리지 않는다. 고대비 윤곽, 글자 안내, 접근성 이름, 새로운 GPU layer/Timer 없음.
- 자르기 좌표 복사는 press 시 원본 크기와 좌표를 함께 고정. 원본/비율이 바뀌었다 되돌아와도 이전 press는 폐기, IME 조합/숨김/최소화에서 복사 금지. 다시 복사 안내.
- 기존 계산 결과·텍스처 계산·복사 형식 불변. 3개 생산 함수 회귀 24902 assertions (V8 assertion 대역), QML 실제 pointer 변경·복원 및 fit/crop/극단 비율 회귀 추가. Qt/Wayland 실제 실행은 별도 CI 필요.

## 실제 전후 evidence
`tests/render_sugar_ratio_frame.py` 및 전용 workflow를 추가했다. 원본/후보의 실제 Qt 입력·state readback, PNG/MP4, first frameSwapped 및 연속 callback 간격을 분리 수집한다. QML import는 단일 URI marker를 치환하고 engine warnings의 binding error를 실패 처리한다. 장면은 synthetic services이며 GPU render time/input-to-photon과 구분한다. 새 CI 결과는 아직 미확인.

자체 리뷰: invalid/zero/subnormal viewport에 0 scale을 전달하지 않고, geometry 교체 중 시각 binding의 null 접근 및 crop mode/valid 상태 직접 판정으로 이전 copy snapshot을 더 방어했다. 최종 생산 JS 회귀 3/3, 24903 assertions V8 대역 통과.
