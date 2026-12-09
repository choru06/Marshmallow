# 앱 실험실: 요청 및 결과 게시 경계

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. AppLabState.complete는 결과를 적용하기 전에 inFlight=null을 게시한다. 동기 busyChanged가 새 선택을 시작하면 이전 결과가 새 선택에 섞이거나 정상 성공이 무시된다. lastOperationChanged 및 selectedIdChanged에서도 예약 이전 재진입이 가능하다. private non-notifying launch/selection/completion gate로 등록 및 결과 적용 전체를 보호하고 exact transport/app identity 확인 후 dispatch한다. 결과를 모두 적용한 뒤 slot을 반환, 반환 신호 중 재진입은 다음 event turn에서 가능. 기존 transport drain/late reply, opaque icon token, 설정 저장 semantics 유지. 외부 의존성 없음.

실제 QML 함수 V8 mock: main 1 pass/4 fail -> 5 pass/0 fail, 27 assertions. 등록/선택 재진입, 완료 중 중복 응답/선택, Loader transport 교체, 동기 완료 및 시작 실패. Qt fixture 추가(미실행). 실제 앱 실행/Qt 통합 미실행. Draft.
