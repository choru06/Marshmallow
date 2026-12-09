# Sugar Crumb — 압축에 따라 살아나는 마스코트 윤곽

기준 main: 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. Sugar Soufflé(#1607)의 접촉·착지·소유권과 Sugar Bloom(#1613)의 색 밀도를 유지한다. 2026-12-10에 조회한 열린 PR에는 Mascot 자체의 윤곽 변경이 없었다. `art/Desktop-Widgets.png`의 기존 실제 QML 안내 렌더를 육안 확인했다(최신 실행 화면은 아님).

## 물성과 표현

- [Apple Meet Liquid Glass, WWDC25](https://developer.apple.com/videos/play/wwdc2025/219/)의 물리적 반응과 [Apple HIG Motion](https://developer.apple.com/design/human-interface-guidelines/motion)의 짧고 정확한 피드백, [Google Material 3 Expressive](https://blog.google/products-and-platforms/platforms/android/material-3-expressive-android-wearos-launch/)의 자연스러운 탄성에서 출발한다. 투명 유리의 시각 효과는 복제하지 않는다.
- [Characterizing the Mechanical and Rheological Properties of Aerated Confectionery Gels (2025)](https://doi.org/10.1111/jfpe.70156), [Optimization and Molecular Simulation of Gelatin-Free Marshmallow Formulation (2026)](https://doi.org/10.1002/fsn3.71898): 기포 구조, 겔의 복원성은 물성에 영향을 준다. 아래 윤곽 계수는 식품 실험에서 측정된 값이 아니라 예술적 근사다.
- 기존 마스코트는 전체 몸체가 늘어나고 줄어들지만 국소 윤곽, 얼굴 간격과 볼, 광택은 같은 원본 형태를 affine scale한다. 실제 그려진 높이에서 기존 compressionDensity를 읽고, 크라운·바닥 반경을 줄여 평평한 눌림과 넓은 접지 면을 표현한다. 눈과 볼은 양옆으로 아주 조금 퍼지고 입은 같은 높이 편차로 내려간다. 광택은 넓어지고 낮아져 눌린 표면의 확산광이 된다. 최대 압축에서 반경 계수 .62→.40, 바닥 14→9px, 얼굴 간격 한쪽 최대 2px, 광택 폭 27→34px(76×60 원본 좌표). 정지, 신장, reduced motion의 기존 좌표는 정확히 보존한다.
- 새로운 애니메이션, 타이머, 그래픽 노드, 셰이더, 레이어, 입력 핸들러 없이 기존 Rectangle 속성만 갱신한다. 고대비·불투명·단순 모드의 장식 제외, 원래 기분, hit plane, 키보드와 터치 소유권은 그대로다. 접촉 위치별 변형은 입력 소유권을 건드리지 않기 위해 이 변경 범위에서 제외한다. GPU 비용은 측정 전 단정하지 않는다.

## 검증

- 원격 실제 JS와 기존/추가 테스트 본문을 V8 assertion 어댑터로 평가: baseline 10 pass / 2 fail, candidate 12 pass / 0 fail, 106768 assertions. Node runner 자체는 아님.
- AmbientMotion 실제 mouse hold/release, body/face/sheen의 국소 좌표 및 원상 복원, high contrast, reduced motion, hidden 정책 검사 추가.
- 기존 Sugar Bloom paired fixture에 양쪽 모두 이미 존재하는 실제 interactive Mascot을 연결. 밝은/어두운 테마에서 기존 정지·점프·정책 캡처 외에 같은 포인터 좌표의 접촉 전/held/settled PNG, contact MP4, dispatch+owner readback 및 frameSwapped 구간의 별도 6회 계측을 저장한다. grabWindow는 timing pass에서 제외. 실제 물리 input-to-photon, GPU render time 및 전체 독립 Wayland 셸 결과가 아니다.
- 현재 작업 환경에서 GitHub checkout DNS 및 Qt 6/PySide6 런타임 미지원. 실제 Qt 및 CI 결과는 별도 확인 전 미검증. #1717 등의 공통 evidence 복구 PR과 충돌하지 않도록 공용 코드 및 workflow 수정하지 않았다. 기존 paired workflow의 사전 검사 실패가 남아 있으면 해당 결과를 그대로 노출한다.

```sh
node --test tests/test_mascot_expression.js
python3 -B tests/shell_components.py --require-runtime --suite ambient_motion
python3 -B tests/test_sugar_evidence.py
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -B tests/render_sugar_bloom.py --repo /path/to/baseline --output-dir /tmp/crumb/baseline
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -B tests/render_sugar_bloom.py --repo /path/to/candidate --output-dir /tmp/crumb/candidate
```

## 역사적 증거 재검증

#1735의 original Sugar Bloom/Soufflé CI는 공통 template 검사 중 다른 fixture의 URI 오류로 종료되었다. 해당 오류의 복구 #1717은 이후 병합되었다. 역사적 재검증 matrix에 #1735의 정확한 base/head를 등록하여 같은 현재 Bloom fixture로 두 revision의 실제 압축과 복원, 캡처 및 타이밍을 독립 비교한다. 병합 여부는 렌더 성공을 의미하지 않으며 결과를 새 CI에서 확인한다.
