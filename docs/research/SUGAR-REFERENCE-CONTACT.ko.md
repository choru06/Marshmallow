# Sugar Reference Contact — 이미지 원본을 변형하지 않는 접촉 가장자리

기준 main `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. ReferenceCard의 기존 MouseArea는 drag 시작 후 row/zoom을 매번 다시 읽어 외부 metadata/preview 변경 또는 zoom 변경을 이전 입력으로 해석할 수 있었다. 마시멜로의 손가락 접촉이 넓게 퍼지는 확산광은 사진 자체가 아니라 3px 장착 가장자리로 제한한다.

- 실제 press에서 board row identity/revision/source/geometry/zoom/canvas와 접촉 위치를 캡처. focus 및 picked 신호 이후 재검증. 중간 row/zoom/표시 변경 및 창 비활성에서 원래 drag 폐기, release 신호 발행 후에도 재검증.
- 이동은 기존 canvas plane을 그대로 사용, world x/y clamp 및 한 번의 moved signal. 마우스 위치 갱신의 실제 release point도 반영. keyboard/accessibility 의미 및 원본 이미지·색 유지.
- 잡고 움직일수록 3px 장착면의 얕은 확산광 범위를 넓힘. theme의 materialEffectsAllowed, gloss/texture 및 high contrast 적용, 별도 clock/Canvas/shader/texture capture 없음. 이미지 내부에 필터나 scale 왜곡 없음.
- V8 실제 QML 함수와 신규 테스트 RED 3 실패→GREEN 3 tests/5887 assertions. 실제 native Qt contact regression 추가. 실제 Qt/실기기/전후 영상 및 frame time 미확인. #1721의 ReferenceBoard 필터 수정과 파일이 겹치지 않는다.

후속 자체 리뷰: contactGeneration을 모든 coordinate/presentation 변경에 증가시켜 transient revoke를 복원해도 이전 release가 발행되지 않도록 강화. 중복 begin도 거부. V8 4 tests / 5912 assertions. 전후 실제 ReferenceBoard native app의 paired workflow를 추가하며 동일 이미지·드래그·보드 commit·frameSwapped·dispatch readback 시나리오 사용. 아직 CI/실측 미확인.
