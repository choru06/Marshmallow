# Sugar Form

공통 곡률 표면의 stroke가 축소된 geometry보다 커질 때 윤곽이 역전되지 않도록 실제 폭을 제한합니다. 기존 연속 곡률 제어점은 유지합니다. 테마 레시피는 RTL에서 즐겨찾기와 제목의 공간을 같은 방향으로 예약하고 글자 배율을 적용하며 접근성 액션을 명시합니다. 모션 레시피 변경 시 색과 테두리를 함께 정착시킵니다. 실제 상호작용 견본은 글자와 버튼의 implicitWidth에 따라 2열에서 1열로 전환합니다. 새 렌더링 레이어나 타이머는 없습니다.

검증: node --test tests/test_sugar_form.js; python -B tests/shell_components.py --require-runtime --suite sugar_form. 실제 Qt 실행, 전후 캡처, 프레임 측정은 CI 및 Wayland 환경에서 별도 확인해야 합니다.
