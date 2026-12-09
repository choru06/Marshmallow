# Sugar Pore — 연속적인 마시멜로 표면

기준 main: 89803b18d0a8aba6cf74be668e802a0a3b59988d. 기존 art/Material-Themes-Light.png 및 Dark.png와 실제 MaterialDecoration을 검토했다. 기존 edgePlan은 개수 변화 시 모든 점을 재배치한다. 마시멜로의 기포는 재질에 붙어 있어 크기가 변할 때 함께 이동해야 한다.

- 이진 역순 좌표의 중첩 표본과 측면/인덱스 seed를 사용한다. 크기/품질 변화는 기존 점의 정규화 위치를 보존하고 새로운 점만 추가한다.
- 얕은 구멍의 빛은 위/왼쪽 음영, 아래/오른쪽 반사로 표현한다. 원래의 2 ellipse/점, 측면당 9/18개 상한과 기존 band/모서리 여백, raster hold 정책, 접근성 정책을 보존한다.
- 식품의 다공성은 [Characterizing the Mechanical and Rheological Properties of Aerated Confectionery Gels (2025)](https://doi.org/10.1111/jfpe.70156)의 기포 구조 및 점탄성 연구에서 출발하되, 이 구현은 실제 재질 시뮬레이션이 아니라 작은 UI 표면의 시각적 근사다.
- 기존 테스트 5개, 신규 2개. V8에서 실제 소스 및 테스트 본문을 assertion adapter로 실행: baseline 5 pass/2 fail (신규 함수 부재), candidate 7 pass, 2374153 assertions. Node 및 Qt runner는 이 환경에서 실행하지 못했다.
- 기존 Sugar Foam paired workflow의 두 revision에 production MaterialSurface, TouchButton으로 동일한 크기 전환을 실행하는 fixture를 추가했다. Light/dark, balanced/detail에 대해 PNG, resize MP4, dispatch/readback, frameSwapped 간격과 QML 경고를 기록한다. 캡처와 타이밍을 분리한다.
- 새 렌더 노드, 셰이더, 반복 타이머는 없다. hash/object 비용 및 실제 GPU 프레임 시간은 아직 실측하지 않았다. offscreen software 결과 역시 물리 입력-광자 지연이 아니다.
- Qt 결과 및 실제 캡처 검토 전 draft를 유지한다.

## 독립 검증 경로 복구

#1751은 병합되었으나 당시 paired CI의 실제 렌더 통과를 아직 확인하지 못했다. Foam의 버튼 시험이 먼저 실패하면 Pore의 실행 자체가 생략되는 의존성을 제거한다. Pore 전용 워크플로 및 독립 CLI로 두 소스 리비전의 MaterialSurface를 검증하고, historical matrix에는 정확한 #1751 base/head를 고정한다. 기존 Foam 검증은 그대로 유지한다. 새 결과는 CI 아티팩트에서 확인한다.
