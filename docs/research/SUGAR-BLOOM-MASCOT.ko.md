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
