# Sugar Foam Scrub — 재생 위치의 말랑한 공기층

기준 main `16a4d8c568bd56edc8df0052e80f53591b2b710f`. 기존 [미디어 이미지](../../art/Media-Controls.png)는 과거 정적 캡처로, 최신 실기기 결과가 아니다. Sugar Ribbon의 관측/미리보기·입력 계약을 유지하며, 마스코트 #1607 및 Atelier #1534와 다른 공통 부품을 변경한다.

## 디자인

- [2025 aerated confectionery gels](https://doi.org/10.1111/jfpe.70156): 젤 네트워크와 기포의 점탄성에서 압축·복원을 차용한다. 실제 재료의 탄성률을 측정한 물리 시뮬레이션은 아니다.
- [Apple HIG Motion](https://developer.apple.com/design/human-interface-guidelines/motion), [WWDC26 spring prototyping](https://developer.apple.com/videos/play/wwdc2026/227/): 사용자 입력 우선, 상태 전달과 중단 가능한 움직임. Liquid Glass의 반사 대신 부드러운 확산광.
- 기존 원형 손잡이 전체의 1.3배 균일 확대를, 고정 입력면 안의 별도 캡슐 그림으로 교체. 최대 강도에서 20px 원형이 24.4px 폭으로 퍼지고 높이가 줄어들며, 둥근 사각형의 면적은 일정하다. 해제 곡선의 음수 위상은 최대 5.5%의 반대 방향 복원으로 제한한다.
- 재질 접촉부는 낮고 넓은 그림자, 넓어지는 확산 하이라이트로 표현한다. 고대비·투명도 줄이기·simple·광택 0에서 이 장식은 생략된다. 기존 색상·포커스·48px 조작 높이·RTL 및 관측 위치 마커 유지.
- 기존 MotionStyle의 stretch/press/release/곡선을 사용한다. 새로운 타이머·셰이더·Canvas·레이어 캡처 없음. 취소·숨김·비활성화·모션 정책 변경에서 이전 애니메이션을 정리한다. 실제 플레이어 쓰기와 위치 좌표의 계약은 변경하지 않는다.

## 검증

- 실제 원격 생산 JS와 기존/신규 테스트 본문을 V8에서 실행. RED: 신규 foamPose 부재 1 실패, 기존 6 통과. GREEN: 7 테스트, 69079 assertions. Node의 전체 런타임을 실행한 결과는 아니다.
- Qt 미디어 테스트에 고정 핸들·면적·레일 정렬·접근성 설정·단일 커밋 검증을 추가했다. 기존 숨김·비활성화 테스트의 그림 상태 단언도 새 압력 모델에 맞췄다.
- 기존 `Sugar Ribbon paired QML evidence` workflow는 이 변경 경로를 감지하며 동일한 실제 QML fixture의 기준/후보 PNG·MP4 및 frameSwapped/입력 readback JSON을 수집한다. 결과가 나오기 전까지 시각적/성능 통과를 주장하지 않는다.
- 이 작업 환경은 GitHub clone DNS 및 Qt 실행이 제한되어 실제 화면, 실기기 GPU 프레임 시간, input-to-photon, 전체 Node/Qt CI를 직접 확인하지 못했다. offscreen 자료 또한 실기기 성능을 대체하지 않는다.

## main 갱신 (2026-12-09)

`ea85ec5a`의 MediaState 재진입 회귀를 보존한 병합 커밋. 기존 테스트 변경은 손잡이 압력·고정 입력면 검증에 국한. 로컬 Node v22 사용 가능하지만 git clone DNS 실패 및 PySide6 미설치 재확인. GitHub CI는 대기 중.
