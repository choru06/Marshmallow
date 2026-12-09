# Sugar Bloom — 공기층의 밀도와 접촉광

기준: `16a4d8c568bd56edc8df0052e80f53591b2b710f`. 기존 MascotExpression의 면적 보존/실제 압축, MotionStyle의 정책과 타이밍은 그대로 유지한다. 별도의 사용자 입력, 반복 타이머, 셰이더, 이미지/텍스처, 레이어 캡처를 추가하지 않는다.

## 조사와 표현

- [Characterizing the Mechanical and Rheological Properties of Aerated Confectionery Gels (2025)](https://doi.org/10.1111/jfpe.70156): 젤라틴 네트워크와 기포 분포에 따라 경도·탄성·점탄성이 달라진다. 시각적 압축에 대응한 하단 색 농도는 이 물성을 표현하는 예술적 모델이며 실제 광학 측정값은 아니다.
- [Apple Meet Liquid Glass (WWDC25)](https://developer.apple.com/videos/play/wwdc2025/219/): 재질과 움직임의 통합, 대비·움직임 줄이기 정책에 따른 효과 축소. 유리의 굴절을 모방하지 않고 불투명한 폼의 산란으로 재해석한다.
- [Material 3 motion system](https://github.com/material-components/material-components-android/blob/master/docs/theming/Motion.md): 기존 공간/효과 분리 및 모션 토큰을 유지한다.
- 저장소 HIG 및 기존 마스코트 PR의 표현·실루엣·호흡 전환을 보존한다. [기존 알림 화면](../../art/Notifications.png)은 Plasma 시기의 기록이며 최신 독립 세션 캡처가 아니다.

## 구현

- 지면에 고정된 기존 접촉 그림자와 더 넓고 옅은 penumbra를 분리한다. 떠오르면 넓고 옅어지며 몸과 함께 올라가지 않는다.
- 실제 painted height가 1 미만일 때만 하단 토스트 색 영역이 확장된다. 호흡/신장/정지에서 원래 색 위치 유지. 질감 0, 단순 그래픽, 불투명, 고대비에서는 새 장식 미표시.
- 기존 76×60 아트워크·얼굴·접근성·이벤트·표정 상태와 호흡/축하 타이밍을 변경하지 않는다. 그림자 최대 82 논리 px; 지면 여백은 기존과 같은 위치이며 폭은 시각적 장식만 해당한다.

## 검증

- 실제 원격 JS와 기존/신규 테스트 본문을 V8에서 실행: RED 신규 2 실패(함수 부재), GREEN 6 테스트 / 94720 assertions. Node의 test runner 자체는 이 환경에서 실행하지 못했다.
- 기존 Qt Quick AmbientMotion 테스트에 실제 penumbra geometry, 숨김 및 그래픽 정책 회귀 추가. Qt 런타임/직접 clone 불가로 QML 테스트 미실행. 기존 check.yml에서 Node 및 Qt 전체 실행 예정이며 통과를 주장하지 않는다.
- 동일 light/dark에서 알림 빈 상태, 타이머 완료, 검색 및 읽음 표정, 38×30과 76×60, reduced motion, high contrast, reduce transparency, texture 0, simple을 실제 화면에서 검증해야 한다. 실제 전후 PNG/MP4 및 frameSwapped 간격, 입력 지연은 아직 미측정. 별도 입력 경로를 만들지 않았다는 구조적 사실은 성능 수치가 아니다.

## 재현 가능한 증거 수집
동일한 fixture를 baseline/candidate의 실제 Mascot.qml에 연결하여 낮/밤, 1×/2×, rest/압축/공중, 단순 그래픽·질감 0·고대비·불투명·reduced motion PNG, 축하 MP4, 이미지 grab과 분리한 frameSwapped 및 QTest dispatch/readback JSON을 생성하는 `tests/render_sugar_bloom.py`를 추가했다. 실행: `python -B tests/render_sugar_bloom.py --repo <worktree> --output-dir <output>` (PySide6-Essentials, ffmpeg). fixture에서의 버튼 클릭이며 물리 입력 지연이나 전체 Wayland 세션의 GPU 프레임 시간은 아니다. CI 실행 결과 및 실제 이미지 검토가 아직 필요하다.
