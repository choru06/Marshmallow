# Sugar Level Grip — 정확한 장력과 크기 변경 경계

기준 `ea85ec5a15775cec6fbdb750ffbe4d824bf0d967`. 음량·밝기 공용 LevelBar는 48px 입력면과 실제 장치 읽기를 유지하며, 손잡이 장식만 늘어나는 기존 동작을 둥근 캡슐 면적 보존으로 발전시킨다. 4×20px 기본에서 26px 높이로 늘어나며 폭을 줄여 설탕 폼의 장력을 표현한다. reduced motion은 기존 즉시 상태 표식(폭 4px)을 유지한다. 새 애니메이션/타이머/셰이더 없음.

기존 drag는 press 좌표와 startValue를 유지하지만 폭/범위 변경 후 새 폭으로 delta를 해석해 값이 점프할 수 있었다. 폭·헤더·범위·스텝 변경 시 기존 입력을 취소하고, 이전 release는 커밋하지 않는다. 장치에서 이미 관측된 값은 그대로 유지하며 새 접촉부터 새 geometry를 사용한다. 숨김·최소화·비활성화 상태를 쓰기 경계에서도 재검사한다. 기존 장치 명령 계약 변경 없음.

검증: 실제 원격 생산 JS와 테스트 본문 V8 RED 2 실패, GREEN 9 tests/433696 assertions. Qt resize 회귀 추가. 전체 Node/Qt CI, 실제 화면 및 GPU 측정 미실행(로컬 DNS 및 PySide6 제한). 시각 자료/실측 없이 성능 개선을 단정하지 않는다.

## 증거 자동화

동일한 production LevelBar를 50%에서 65%와 75%로 각각 눌러 단일 write와 실제 값을 확인한다. 라이트/다크의 rest/held/settled 영상과 별도 타이밍 패스의 frameSwapped p50/p95/p99 및 QTest held readback을 수집한다. 기존 fixture helper의 바인딩 경고 검사 및 source_commit 기록을 재사용한다. `.github/workflows/sugar-level-grip-evidence.yml`은 PR 기준/후보를 같은 offscreen 환경에서 실행한다. 후보만의 resize 취소는 Qt 회귀에서 검사한다. 아직 실행 결과 없음. 사용자 모션 곡선의 overshoot가 있어도 실제 높이는 20~26px에 제한한다.

## 자체 리뷰 보강

Behavior가 release 대상 20px을 이미 향하고 있을 때 숨김/장치 교체가 발생하면 대상 변경이 없어서 기존 writer가 계속될 수 있다. 기존 그립 NumberAnimation을 명시적 단일 writer로 이동해 숨김·취소·좌표 폐기·모션 레시피 변경 시 stop 및 직접 정착. 새 애니메이션 객체를 추가하지 않았다. Qt 숨김 중 release 회귀 추가(미실행).

## Wave main 갱신

`6e0fc25924f6a6250a04f371ccce7c80951d0bc1`의 wheelStream/steppedValue/rememberWrite, device+axis+session wheel 정책, 범위 변경 resetTarget, focus loss 취소, finite write 검사 및 별도 wheel 회귀를 모두 보존한 병합. 기존 grip, width/header retire, 직접 action guard만 재적용. 새 LevelGeometry로 대상 테스트 재실행 예정. 이전 main 검증은 새 합성본의 검증으로 오해하지 않는다.
