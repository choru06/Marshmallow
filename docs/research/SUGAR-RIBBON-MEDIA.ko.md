# Sugar Ribbon — 재생 위치와 손끝 사이의 설탕 리본

기준 main: `8c1df618aee53ad01af8330087ff28e29db6db86`. 기존 [Media-Controls.png](../../art/Media-Controls.png) 캡처는 단일 가는 레일과 원형 손잡이를 보여 준다. 과거 캡처이며 최신 실행 결과는 아니다. 기존 #827/#833 통합 및 미디어 타임라인의 관측 위치 마커를 재사용하고, 열린 마스코트 탄성 PR 및 공통 Sugar Skin 변경과 겹치지 않는다.

## 디자인 가설

- [2025 aerated confectionery gels](https://doi.org/10.1111/jfpe.70156): 기포 분포와 젤 네트워크의 점탄성. 두 끝을 잡아당긴 설탕막의 비유를 적용한다(실측 물성 시뮬레이션 아님).
- [Air inclusions and light scattering](https://www.sciencedirect.com/science/article/pii/S0308814621005859): 공기층의 확산광. 유리처럼 날카로운 반사 대신 넓은 손잡이 하이라이트.
- [Apple Liquid Glass](https://developer.apple.com/videos/play/wwdc2025/219/), [CHI 2026 expressive design](https://doi.org/10.1145/3772318.3790373): 재질과 입력의 관계, 장식보다 상태 식별. Apple의 유리 형태를 모방하지 않는다.
- [Qt Quick performance](https://doc.qt.io/qt-6/qtquick-performance.html): 기존 사각형/바인딩을 활용하며 새 타이머, Canvas, 레이어 캡처, 셰이더, 레이아웃 변동을 추가하지 않는다.

## 동작

제어 센터와 펼친 진행 중인 일에서 공통 MediaSeekBar를 사용한다. 현재 관측 위치와 미확정 탐색 위치 사이에만 둥근 리본을 그린다. 뒤로 탐색할 때에도 이전 재생 지점까지 연속된 범위를 읽을 수 있다. 기존 관측 마커와 채움은 유지하고, 가까운 위치에서는 중복 표시를 하지 않는다. 릴리스/취소/트랙 변경/숨김 때 사라진다. 그림만 바뀌며 48px 조작 영역, 키보드, 스크린 리더, seek 요청 계약에는 손대지 않는다. 모션 줄이기/0ms에서 리본 높이 고정, 고대비/투명도 줄이기/simple에서는 불투명 윤곽선만 표시한다. 광택 설정 0에서는 손잡이 하이라이트가 사라진다.

## 검증 및 한계

- 생산 JS 수식을 V8에서 579개 조합으로 실행했다. 정방향·역방향·RTL·경계·작은 폭·숨김·잘못된 관측 포함. 기존 코드에는 새 함수가 없어 사전 실패했다.
- `node --test tests/test_media_timeline.js` 및 `python3 -B tests/shell_components.py --require-runtime --suite media`는 CI 대상이다.
- 실제 Qt/Wayland 런타임은 현재 작업 환경에 없다. 신규 PNG/MP4, frameSwapped 간격, 입력 지연의 실측은 미완료. 기존 PNG는 참고만 한다. 전체 세션, 실제 GPU 및 input-to-photon은 별도 장비 검증이 필요하다.

## 전후 기록 자동화

`tests/render_sugar_ribbon.py`를 같은 환경에서 기준판/후보판에 각각 실행한다. 실제 공통 MediaSeekBar에 예시 재생기 상태를 연결하고 라이트/다크, 앞/뒤 탐색, 취소/확정을 재현한다. PNG 및 MP4와 별도 패스의 frameSwapped 간격 p50/p95/p99, QTest 입력→editing 읽기 지연을 기록한다. `.github/workflows/sugar-ribbon-evidence.yml`의 artifact로 업로드하며 실제 결과를 확인하기 전에는 성능/화면 검증을 통과로 간주하지 않는다.
