# Sugar Choice Seal — 선택의 의미와 포커스 보존

기준 main `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 공통 Segmented는 선택 캡슐의 탄성과 실제 선택 표시를 이미 분리한다. 그러나 기존 chooseIndex는 forceActiveFocus 이후 options[next]를 다시 읽고, delegate의 클릭/접근성 경로는 현재 modelData를 바로 읽는다. 포커스 신호의 동기 재진입이나 동적 옵션 교체는 이전 입력을 다른 의미로 바꿀 수 있다.

입력 시 index/value/label/revision을 캡처하고 모델 교체 또는 표시 종료 시 세대를 폐기한다. 마우스·터치·Space는 시작한 선택을, 화살표/Home/End는 포커스 발행 전 선택을 검증한다. 접근성 토글 및 Enter도 공통 검증 경계를 통과한다. 새 시각적 모션/타이머/렌더 패스 없음. 기존 탄성 표시 및 48px 조작면 유지.

검증: V8에서 실제 생산 JS와 테스트 본문을 실행, RED 1 실패 → GREEN 1 test/115 assertions. Qt 접근성 suite에 모델 교체·숨김 복귀·새 입력 테스트 추가. 전체 Node/Qt 및 실제 화면 실행은 미확인(컨테이너 GitHub DNS 차단, PySide6 없음). Draft PR에서 CI 확인 필요.
