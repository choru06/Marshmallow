# Sugar Beads — 창 상태의 분리와 응집

기준: `16a4d8c568bd56edc8df0052e80f53591b2b710f`. 앱 바의 기존 상태 표식은 창 하나에서 여러 개로 바뀔 때 primary offset이 순간 이동하고 secondary bead는 fade만 적용했다. 작은 표식에도 화면의 인과 관계를 보여주는 HIG 공간 전환을 적용한다.

## 표현
- [Material 3 motion system](https://github.com/material-components/material-components-android/blob/master/docs/theming/Motion.md)의 공간·효과 분리, [Meet Liquid Glass](https://developer.apple.com/videos/play/wwdc2025/219/)의 재질과 연속성, [aerated confectionery gels 연구](https://doi.org/10.1111/jfpe.70156)의 기포·탄성 개념을 참고한다. 이는 기포 분리의 시각적 은유이지 실제 유체 시뮬레이션이 아니다.
- 실제 창 개수는 즉시 반영하고, 표식은 기존 width spring 위에서 하나의 진행도로 0→6px 폭, 0→4px 간격, 중심 이동을 공유한다. 좌우 외곽이 항상 전체 중심을 기준으로 대칭이고 bead가 분리·응집할 때 간격이 유지된다.
- 기존 진행/전경/주의 표식, 접근성 이름, 실행 이벤트, 48px 이상의 터치 영역은 유지한다. reduced motion의 기존 비공간 경로 유지, 숨김이나 모션 signature 변경 시 split 즉시 정착. 새 타이머, 셰이더, Canvas, 레이아웃 변경 없음.

## 검증
- 원격 JS + 기존/신규 테스트 본문을 V8에서 실행: 신규 1 RED (splitPose 부재), 전체 4 GREEN / 4120 assertions. 전체 Node test runner는 실행하지 못했다.
- Qt fixture에서 중간 프레임의 대칭/간격, 반전 연속성, 조작 영역 불변, reduced motion 정착을 검증하는 회귀 추가. Qt 실행 환경 제한으로 미실행.
- #1541은 미리보기 visibility 및 identity, #1585는 reachability 영역으로 확인한 패치의 변경 hunk는 겹치지 않는다. 같은 파일을 편집하므로 병합 순서에 따라 충돌 확인 필요.
- PNG/MP4, frameSwapped 분포, QTest dispatch 및 실기기 input-to-photon 미측정. 기존 CI 통과 및 실제 전후 비교 후 병합한다.

## 재현 가능한 증거 수집
`tests/render_sugar_beads.py`는 기존 dock fixture 생성기와 동일한 Qt 테스트의 theme/task stand-in을 사용한다. 실제 ScreenShell.qml의 앱 바와 저장소 아이콘·팔레트를 렌더링한다. 낮/밤, 단일→다중→단일, 반전, reduced motion의 PNG/MP4, 실제 delegate geometry, 이미지 grab과 분리한 frameSwapped 및 QTest activation dispatch/readback JSON을 baseline/candidate로 비교한다. 앱 아이콘 외부 검색은 대역이며, 실기기 컴포지터·GPU·입력 지연 검증은 아니다. 실행: `python -B tests/render_sugar_beads.py --repo <worktree> --output-dir <output>` (PySide6-Essentials, ffmpeg). CI 및 실제 캡처 검토 미완료.
