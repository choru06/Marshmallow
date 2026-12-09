# Sugar First Paint — 재질의 첫 렌더 수명
기준 a71d92b0f9588771014f91f1316386182dcb86b1. #1386 runtime job 147986327621에서 settings suite에 Config.materialOptions, secondary 및 PressSurface.activeEffects binding loop 경고가 실제 발생했습니다. MaterialSurface는 finishRequested의 변경 처리 도중 Loader.active를 설정해 child가 그 자리에서 palette/activeEffects를 다시 읽을 수 있습니다. 이 동기 재진입 경로를 없애는 것이 본 PR의 목적입니다. 다른 두 Config 경고도 사라지는지는 실제 Qt 검증 전 확정하지 않습니다.
- 최초 1회 raster 생성만 owned zero-delay coalescer로 넘기고, 그때의 최신 finishRequested를 다시 확인. 같은 턴에 철회된 요청, 0-size, hidden/minimized 창은 생성하지 않음. 이미 생성된 cache는 기존 계약대로 유지. hidden/minimized에서는 Canvas와 GPU glass 표시 및 repaint를 막음.
- 기존 시각 재질/입력/캐시·resize hold 계약 유지. 첫 재질에 최대 한 event-loop turn의 지연이 생기는 것은 의도적이며 대기 clock은 유휴시 정지. 기존 즉시 생성에 의존하던 테스트는 생성 완료를 기다리도록 수정하되 cache identity, 가시성, raster count 검증은 유지.
- 실제 함수 V8 16 상태 조합, Node regression 2개와 실제 Qt Quick rapid enable/withdraw/zero-size/cache regression 추가. 실제 CI/프레임 측정 전 Draft. 전체 binding loop 해결을 주장하지 않음.
