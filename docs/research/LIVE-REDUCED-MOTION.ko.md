# 실행 중 Reduce Motion 설정 전환

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. 기존 config reload는 키/Smithay grab/터치/Overview press를 기다리지만 compositor viewport swipe를 누락하고, 새 duration=0을 다음 애니메이션에만 반영합니다. 따라서 이미 시작한 fade/settle/reveal이 이전 시간으로 계속되고 닫힌 창의 texture가 남을 수 있습니다. [Apple Reduce Motion](https://support.apple.com/guide/mac-help/reduce-screen-motion-mchlc03f57a1/mac), [WCAG 2.3.3](https://www.w3.org/WAI/WCAG22/Understanding/animation-from-interactions.html)의 불필요한 모션 중단 원칙을 참고합니다. #1428/1458/1512 입력 recognizer 수정과 다른 config transaction 경계입니다.

성공한 설정 적용 직후 비활성화된 채널의 시각 잔여 상태만 정리. window fade/close texture, viewport slide/strip settle, overview reveal/exit를 각각 독립 처리하고 committed geometry, workspace, selection 유지. 좌표 변경은 같은 dispatch에서 pointer refresh. 실제 진행 중인 swipe/reorder는 설정 적용 보류. 다른 duration의 기존 애니메이션은 재시작하지 않음. 실패한 keymap/config는 기존 상태 유지. 추가 타이머/의존성 없음.

회귀: 실제 TestServer 창 minimize→설정 적용, viewport offset, Overview reveal/selection; worker 결과를 ready channel에 넣고 swipe 종료 전후 적용 시점 검증. Rust compiler/Qt/GPU 부재로 실행하지 못함. 실제 reduced-motion 전환의 스크린 캡처/프레임 시간과 HCI stacked PR 통합 검증 필요.
