# 야간 모드: 극지방 및 시간대 독립적인 일출·일몰 전환

기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 sunEdges가 호스트 local noon을 기준으로 polar 상태를 선택하며 극야 이후 첫 sunrise 전에는 last edge가 없으면 neutral을 반환했습니다. Tromsø 2026-01-15 10:41 UTC(기존 천문 근사식) 직전 잘못된 off 상태 재현. 극일 경계의 no-op next도 발생. 기존 custom schedule DST 처리, helper 선택/override 및 UTC sunrise 식은 유지. [NOAA Solar Calculator](https://gml.noaa.gov/grad/solcalc/)의 태양 시간과 고위도 근사 한계 참고.

관측한 연속 solar transit의 중간점으로 각 solar day를 구획. polar-night 전체 구간과 일반 night의 앞/뒤 구간을 합치고 실제 상태 변화만 edge로 노출. scan 양쪽 경계는 가짜 전환이 아니므로 제거. 이전 edge가 없더라도 구간 membership으로 현재 상태 결정. Host timezone에 의존하지 않고 7회 sunTimes(기존 5회)로 제한. 극지방 날짜 경계는 daily astronomy 근사의 명시적인 정책이지 정밀 천문 관측이 아님. 기존 short horizon 밖 next는 null 유지.

V8 production JS: 13693개 next edge 검사, 후보 no-op 0, 과거 edge 0. 기존 no-op 65 (기존/후보 next 존재 표본 수는 다를 수 있음). 추가 regression과 실제 Node TZ 확인은 별도 후속 기록. 실제 gamma helper, 디스플레이 색 측정 미검증.
