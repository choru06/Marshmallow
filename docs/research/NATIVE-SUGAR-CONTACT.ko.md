# Native Sugar Contact — 손끝이 기억되는 설탕막
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 셸 PressSurface의 검증된 contactRimPose를 네이티브 MallowButton/MallowTabButton에 공유합니다. 기존 중심형 rim은 누른 위치와 무관했으므로 정규화된 최초 passive contact를 기록, 실제 input plane/grab을 변경하지 않고 공통 pressure clock으로 좌/우·하단에서 빛과 눌림의 방향이 바뀝니다. 수평 gradient 1개는 center/idle에서 숨김, 기존 세로 rim 유지, 새 animation/Canvas/레이어 없음. primary/checked/keyboard focus·reduced motion·high contrast 정책과 0-strength/hidden에서는 효과를 끄며, 키보드 입력은 중심 fallback. 실제 위치는 영구 저장하지 않음.
검증: 실제 helper V8 1600 normalization 및 6400 policy 조합, 기존 shared lighting 좌우/하단/중심 검증. Node 및 실제 Gallery pointer/keyboard regression 추가. 로컬 Qt 부재로 actual Qt/CI/화면 및 입력 실측은 미완료. Draft.

## 전후 증거
기존 Native apps / MallowKit tactile-evidence를 확장하여 동일 실제 Gallery의 밝은/어두운 baseline과 candidate에서 left/centre/right/bottom 실제 QTest 접촉 PNG와 영상, 위치별 press/release frameSwapped 간격과 dispatch/readback 원시 표본을 수집합니다. 새 native rim이 존재하는 경우 접촉 좌표 오차 ≤0.05 및 좌우에서만 side rim 활성인지 검증합니다. baseline에는 해당 motion object가 없을 수 있습니다. 실제 CI·영상은 아직 실행/검토 전이며 GPU 시간이나 실기 입력 지연이 아닙니다.
