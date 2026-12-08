# MallowKit — Sugar Touch / 설탕 막과 공기층

## 설계 근거
- [Characterizing the Mechanical and Rheological Properties of Aerated Confectionery Gels (2025)](https://onlinelibrary.wiley.com/doi/10.1111/jfpe.70156): 마시멜로의 기포·젤라틴 네트워크에 의한 점탄성에서 압축과 복원이라는 은유를 가져왔다. 실제 식품의 물성 계수를 추정하거나 시뮬레이션했다는 의미는 아니다.
- [Material 3 Expressive for Wear OS](https://android-developers.googleblog.com/2025/08/introducing-material-3-expressive-for-wear-os.html): 상태 간 연속적 형태 변화.
- [Apple HIG Motion](https://developer.apple.com/design/human-interface-guidelines/motion): 입력에 따른 의미 있는 피드백, 접근성 정책.
- 기존 `PressSurface.qml`의 edge light와 `docs/design/MOTION.ko.md`의 고정 입력 평면 규칙을 MallowKit에서도 적용. 기존 셸 통합 PR들의 배경/독/마스코트 변경은 포함하지 않는다.

## 표현 및 예산
- 스위치: 지름 20px 원의 면적 A=100π. 가로 폭 w≥20일 때 캡슐 높이 h는 A=wh−(1−π/4)h²의 작은 근이다. w<20은 세로 캡슐을 같은 식으로 계산. 18–26px로 폭을 제한하여 실제 트랙 내부를 유지한다. 면적은 투영 면적이며 체적/물리 시뮬레이션은 아니다.
- 기존 press/release 및 settle 곡선 사용. stretch=0은 변형하지 않음. 입력·레이아웃·checked·키보드·RTL 상태는 기존 Qt Switch가 소유.
- 일반 버튼/미선택 탭: 호버 때 위쪽 얇은 빛, 압축 때 아래쪽 빛. 기존 압력 clock을 재사용, 호버에는 단조 효과 clock 하나만. 선택/강조/키보드 포커스·비활성·숨김·reduced motion·저전력·고대비·투명도 줄이기에서는 생략. 글자 중심 영역, 의미 색상, 입력 크기 유지. Canvas·새 GPU shader·레이어 캡처·반복 타이머 없음.
- 스위치의 정적 얇은 표면 반사는 재질 정책을 따르며 모션을 만들지 않는다.

## 검증 절차
기준은 `f09560a1eba622af6ceb18e505e0792bed52b47a`의 소스 및 저장소의 art/Native-Landscape.png, art/Improvements-Controls.png. 기존 이미지는 이번 변경의 전후 실측이 아니다.
```sh
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python -B -m unittest apps.native.tests.test_qml.QmlTests.test_switch_and_tab_use_shared_motion_and_real_input apps.native.tests.test_qml.QmlTests.test_tactile_rim_preserves_input_and_obeys_accessibility -v
```
실제 Qt 테스트에서 압축 면적, 트랙 범위, 입력 평면, 모션 줄이기 도중 복원과 경고 여부를 검사한다. 동일 해상도·테마에서 Gallery의 휴식/hover/press/release를 전후 캡처하고, 60/120Hz Wayland 실제 프레임 및 입력→첫 프레임 시간을 비교하는 것은 별도의 실기 검증 필요. 로컬 Qt/Wayland 런타임이 제공되지 않아 실제 화면·영상·프레임 시간은 이번 작업에서 검증하지 못했다.

실제 커밋의 capsuleHeight 함수 본문을 JS 런타임에서 그대로 실행: 폭 18–26px, 0.001px 간격 8,001개; 위치 5개씩 40,005개 트랙 경계 확인. 최대 면적 오차 1.137e-13 px², 높이 13.613–21.316px. 이는 기하 수식 검증이지 GPU/Qt 렌더링 프레임 측정이 아니다.
작업 중 main이 c3181f59b5610884e5301485bf55f58224fda83a로 이동하여 컴포지터 변경 7개와 충돌하지 않는 것을 확인하고 통합했다.

## 전후 기록 도구 (실제 Gallery)
`tests/render_mallowkit_touch.py`는 같은 실행기를 서로 다른 Git checkout에 적용한다. PySide6 및 ffmpeg(동영상 인코딩에만 선택 필요)가 필요하다.

```sh
# PR 브랜치에서, 두 checkout의 동일 Qt/Python 환경 사용
git worktree add --detach /tmp/mallow-base c3181f59b5610884e5301485bf55f58224fda83a
python tests/render_mallowkit_touch.py --repo /tmp/mallow-base --output /tmp/mallow-evidence/before
python tests/render_mallowkit_touch.py --repo . --output /tmp/mallow-evidence/after
# 각각 --dark를 추가해 별도 output으로 다크 모드 기록
```

실제 버튼/스위치에 QTest 이벤트를 전송하고 휴식·hover·press·스위치 압축·정착 화면의 PNG를 기록한다. ffmpeg가 있으면 25fps MP4를 생성하고 없으면 프레임 PNG를 보존한다. 캡처와 별도 패스에서 QTest 이벤트 전달+pressed 읽기 시간 24회, 각 press/release 구간의 frameSwapped 콜백 간격을 표본화한다. 콜백이 부족하면 complete=false이며 GPU render time이나 실제 입력→광자 지연을 뜻하지 않는다. 녹화의 nominal FPS와 실제 captureTimesMs는 구분한다. 실제 기기 Wayland/GPU 비교는 여전히 필요하다.
