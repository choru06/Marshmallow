# Cream Well — 입력 표면의 초점과 재질 수명
기준 8c1df618aee53ad01af8330087ff28e29db6db86. 기존 MallowInputWell은 Behavior.enabled를 바꾸지만 현재 effect writer를 직접 정지시키는 경계가 없고, 재질 강도가 0인 경우에도 lip을 활성화합니다. 네이티브 입력 필드/멀티라인 편집기의 공통 표면입니다.
- 원래 NumberAnimation 수를 늘리지 않고 explicit 단일 effects clock으로 교체. 초점 획득은 press time, 초점 이탈은 release time. 중간 반전은 현재 depth에서 다시 시작. edge 폭도 2–4px로 압축·회복. 실제 포커스 outline·선택색·입력·레이아웃은 즉시/고정. 고대비, 움직임 줄이기, 읽기 전용, 숨김, 최소화, 재질 0에서는 정지/정확한 endpoint.
- 기존 finishAllowed 바인딩은 0 강도에서 true일 수 있음. 후보 실제 함수 V8 6개 lifecycle 상태 및 14 강도 사례 통과. Node와 기존 Gallery Qt 회귀 추가. 기존 native-apps.yml 경로로 CI 및 tactile evidence가 실행되지만 해당 capture는 switch/button 중심입니다. 입력 well 실제 화면/영상·성능 실측은 아직 미완료. Qt/CI 전 Draft.
