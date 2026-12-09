# Sugar Weather Readout — 온도의 실루엣과 읽기 우선순위
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 날씨 위젯은 52px 장식 glyph와 48px 새로고침을 고정한 채 온도를 elide하며 30/36px 고정 폰트로 textScale을 무시합니다. 실제 측정된 온도 글자 폭에 따라 3→2→1열로 재배치하고, textScale 기반 typography 및 tabular 숫자 적용, 극소 폭에서 줄바꿈으로 숫자 보존. 같은 refresh/glyph 인스턴스 사용, 기존 observation/accessibility summary와 provider·애니메이션 계약 유지. 상세 정보 큰 글꼴에서도 1열로 전환. 추가 clock/Canvas 없음. V8 420 배치 조합, Node 회귀 및 실제 Qt fixture 추가. 실제 Qt/CI/화면 검증 전 Draft. #1452는 provider 별도 수정.

## 좁은 동작 행과 전후 증거
하단 출처·재시도·지역 동작도 실제 intrinsic 폭이 부족하면 단일 열로 재배치. 별도의 paired QML CI는 동일 실제 Widget을 420/180/100px, 1.0/1.3 textScale, 밝음/어두움, simulated observation 및 오류 상태에서 baseline/candidate 렌더. PNG/MP4, 실제 표시 숫자 및 글꼴·기하·truncated, width별 6회 QTest refresh dispatch/readback 및 frameSwapped intervals. candidate 숫자와 48px 새로고침 검증, 캡처/계측 분리. 실제 CI 성공 및 화면 검토 전이며 GPU/input-to-photon 측정이 아님. #1403 기존 renderer 수정과 별도 파일.
