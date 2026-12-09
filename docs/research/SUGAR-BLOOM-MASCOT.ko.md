# Sugar Bloom — 실제 폼 압축과 표면 밀도

기준: `da4bce187ead90236a5bd12cf4e152bbd63aafb8` (해당 네 파일은 이전 기준 16a4d8c5와 동일). 기존 MascotExpression의 면적 보존과 MotionStyle 유지. 최초 PR의 penumbra는 병행 작업 #1607 Sugar Soufflé의 contactLight와 중복됨을 자체 리뷰에서 확인했으므로 제거한다. 이 PR은 실제 높이에 따른 하단 재질 밀도만 다룬다. #1607의 터치·착지·빛 표현을 수정하지 않는다.

## 조사·구현
- [Characterizing the Mechanical and Rheological Properties of Aerated Confectionery Gels (2025)](https://doi.org/10.1111/jfpe.70156): 젤라틴 및 기포 구조에 따른 점탄성. 시각 압축에 대응한 하단 색은 예술적 모델이며 광학 측정값이 아니다.
- [Apple HIG Motion](https://developer.apple.com/design/human-interface-guidelines/motion), 저장소 HIG의 공간/효과 분리. 실제 painted height가 1보다 작을 때만 토스트 하단 색 영역을 확장하고 농도를 조금 높인다. 기존 질감 강도 0, 단순 그래픽, 불투명/고대비의 정적 정책 유지. 추가 노드, 타이머, 그림자, 셰이더 없음.
- 일반 점프·호흡·향후 접촉/착지 구현에 독립적으로 실제 bodyScaleY를 읽는다. bodyPose 자체와 지면 shadowPose는 변경하지 않는다.

## 검증
- 원격 JS와 기존/신규 테스트 본문 V8: RED 1 → GREEN 5 tests / 86705 assertions. 최초 브랜치의 6개 테스트 기록은 제거된 penumbra까지 포함했으므로 최종 검증으로 사용하지 않는다.
- Qt AmbientMotion에 실제 gradient stop·압축/신장·질감 0 및 reduced motion 회귀 추가. Qt/실기기 미실행.
- 기존 `tests/render_sugar_bloom.py`와 paired workflow는 유지: 동일 baseline/candidate의 actual Mascot 1×/2×, 낮/밤, 압축·공중·정지·정책별 PNG 및 MP4, QTest dispatch/readback와 frameSwapped JSON. GPU/물리 입력 지연이 아니며 CI 결과 대기 중.

## #1607 병합 이후 통합 검증 (2026-12-09)

- `wave8-merge`의 Sugar Soufflé 구현을 기준으로 `compressionDensity`와 두 gradient stop만 추가했다. 터치 소유권·취소·짧은 클릭·키보드 피드백, 접촉 반동, 착지 시간 분배, contactLight의 penumbra·crown sheen은 유지한다. 밀도는 이 모든 동작을 합성한 최종 `bodyScaleY`를 읽으며 별도 타이머나 접촉 그림자를 추가하지 않는다.
- HEAD의 기존 JS 8개와 #1613의 밀도 테스트를 모두 보존하고, 접촉·착지 압축 및 흡기·반동 신장에서의 밀도를 확인하는 교차 테스트를 추가했다. `node --test tests/test_mascot_expression.js tests/test_list_lis.js`: 13개 통과, 실패·취소·건너뜀 0개 (마스코트 10개, LIS 3개). 밀도 구현 추가 전에는 신규 JS 2개가 함수 부재로 실패함을 확인했다.
- 기존 AmbientMotion 테스트를 유지하고 #1613의 gradient stop 회귀와 접촉·착지광 교차 회귀를 추가했다. Windows 작업 환경에 Qt 6 테스트 런타임이 없어 `python -B tests/shell_components.py --require-runtime --suite ambient_motion`은 런타임 탐색 실패로 종료했다. QML 실행·PNG/MP4 렌더링·실기기 결과는 미검증이다.
- Bloom 캡처 스크립트의 Python 구문 및 `render_scene`의 명시적 shell URI 치환은 통과했다. `python -B tests/test_sugar_evidence.py`는 4개 중 기존 `render_sugar_type_fit.py` fixture의 URI marker 누락으로 오류 1개가 발생했다. 해당 파일은 HEAD와 동일하며 HEAD 본문에서도 같은 오류를 재현했다. 새 paired workflow의 공통 사전 검사도 이 별도 fixture 문제가 해결되기 전에는 통과하지 못한다.
- 추가 전체 Node 검사(`node --test --test-reporter=tap tests/test_*.js`)는 당시 공유 작업 트리에서 1,372개 중 1,355개 통과, 17개 실패였다. 실패는 `test_app_lab_transport.js`(8), `test_favorite_launcher_route.js`(1), `test_focus_geometry.js`(1), `test_hig_motion.js`(2), `test_notifier_widgets.js`(1), `test_pairing_recovery.js`(1), `test_profile_launch_queue.js`(2), `test_text_unicode_pages.js`(1)에 분포한다. 지정된 파일 소유권 밖이므로 수정하지 않았으며 전체 저장소 통과를 의미하지 않는다.
