# Sugar Tension Grain — 손끝의 장력과 설탕 알갱이

기준 main `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 기존 Sugar Grip은 캡슐의 투영 면적을 보존하며, Sugar Detents는 실제 releaseCandidate에서 불투명 알갱이를 표시한다. 이 개선은 hold-confirm을 기다리는 상태가 텍스트 하나에 의존하는 문제와 얇은 손잡이의 단조로운 재질을 해결한다.

- [Characterizing the Mechanical and Rheological Properties of Aerated Confectionery Gels](https://doi.org/10.1111/jfpe.70156): 공기층과 젤 네트워크가 탄성/접착에 영향을 준다. 물리 시뮬레이션 대신 압축이 진행될수록 얇고 길게 퍼지는 확산광을 표현한다.
- [CHI 2026 Expressive Design](https://doi.org/10.1145/3772318.3790373): 상태 표현과 움직임의 결합. 실제 hold 대기에는 빈 알갱이, 준비 완료에는 채운 알갱이. 색상뿐 아닌 실루엣 차이와 기존 한글 안내/접근성 설명이 함께 의미를 전달한다.
- 기존 recognizer의 awaitingHold와 releaseCandidate만 읽는다. 새 타이머/입력 권한/렌더 패스 없음. 기존 settle phase, 48px 조작면, 상/하 방향, hint 영역 및 실제 명령 유지.
- 광택은 theme의 semantic color와 glossStrength를 사용하고 high contrast/reduce transparency/simple/0 광택/제한된 높이에서 생략. hold 의미는 움직임 줄이기에서도 유지한다.
- Qt Quick의 단순 Rectangle scenegraph 사용. [Qt Quick 성능](https://doc.qt.io/qt-6/qtquick-performance.html). 렌더 비용 개선을 실측 없이 단정하지 않는다.

V8에서 실제 생산 JS와 신규 테스트 본문 실행 RED 2 실패 → GREEN 2 tests / 15147 assertions. Qt surface 회귀 및 기존 paired evidence fixture에 동일 기준/후보 실제 hold 대기/준비 PNG 시나리오 추가. 전체 Node/Qt 및 실기기 미실행, CI artifact 확인 필요.
