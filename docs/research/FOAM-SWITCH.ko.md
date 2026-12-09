# Foam Switch — 네이티브 앱의 공기층 탄성
기준: main `8c1df618aee53ad01af8330087ff28e29db6db86`. 셸 ListRow/RowCapsule은 이미 이동 중 단면적을 보존하지만 MallowSwitch는 contact clock에만 연동됩니다. 재생 바 #1218, 마스코트 #1198, 시트 #1248, 선택 표시 #1305 및 LevelBar #1223은 진행 중이어서 이번 범위에서는 수정하지 않습니다.

## 디자인 근거
- [Apple HIG Motion](https://developer.apple.com/design/human-interface-guidelines/motion): 짧고 직접적인 피드백, 동작 설정 존중.
- [Material 3 motion](https://m3.material.io/styles/motion/overview): 공간 운동과 효과 트랙 분리.
- [Characterizing the Mechanical and Rheological Properties of Aerated Confectionery Gels](https://doi.org/10.1111/jfpe.70156): 젤라틴 망에 갇힌 공기층과 점탄성. 실제 재료 시뮬레이션이 아니라 2D 실루엣의 단면적 보존이라는 의도적인 근사.
- [Marshmallow HIG](../DESIGN.ko.md): 기존 시맨틱 색, 48px 입력 영역, 토큰, 움직임 줄이기 유지.

## 구현
기존 thumbPosition/Span의 두 animation만 활용. 위치의 4p(1-p) envelope과 접촉 변형을 포화 결합해 최대 26px, 원형 복귀 및 단면적 π·10² 보존. 명목상의 이동 중심을 따라가고 4px inset에서만 제한. 양방향/빠른 전환/외부 변경은 동일 규칙. 눌림의 기존 반동(최소 18px) 유지. 고정 Qt Switch 입력·checked·접근성은 건드리지 않음.
트랙은 기존 색의 넓은 중심을 유지하면서 위쪽은 작은 음영, 아래쪽은 반사광. 기존 gloss/texture 설정과 materialEffectsAllowed, focus/disabled에 종속. 손잡이 반사광의 확산 폭은 같은 실루엣에 따라 변함. 추가 타이머·Canvas·셰이더·layer·별도 scene item 없음.

## 검증
- `node --test tests/test_native_switch_foam.js`: 실제 QML 바인딩/함수 추출, 단면적/경계/RTL/동시 변형/중립화. baseline 실제 width binding 중간 위치 20px → 목표 26px(RED).
- native Qt gallery 회귀: 외부 변경, 중간 변형, 반전, 숨김/disabled/reduced-motion 중화(기존 테스트 포함), 입력과 레이아웃 불변.
- 기존 Native apps / MallowKit → tactile-evidence에서 같은 renderer로 base/candidate 밝은/어두운 Gallery를 캡처. 06-switch-travel.png는 실제 중간 pose가 관측될 때만 생성. report.json에 중간 좌표·크기와 컨트롤별 QTest dispatch/readback, frameSwapped 간격의 raw samples 포함. MP4는 실제 press/release 및 별도의 외부 전환을 포함하며 명목 25fps, 소프트웨어 offscreen. 프로그램 변경 중간 pose는 고속 샘플링의 별도 PNG로 기록.
- 로컬 Git 직접 접근 및 PySide6 미지원. 실제 Qt 실행 및 CI artifact 검증 전 Draft. 화면·영상·GPU 프레임 시간·실기 입력 지연이 측정되었다고 주장하지 않음.
