# IME opt-in helper의 시작·종료 수명 계약

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. setEnabled는 requested/reset/message를 게시한 뒤 무조건 worker.running=true로 전환하므로 QML 동기 disable이 들어오면 취소된 helper가 실행될 수 있습니다. 종료 처리 중 새 enable이 끼어들거나 label 상태 게시 중 disable되면 이전 세션 데이터가 남을 수 있습니다. Quickshell [Process](https://quickshell.org/docs/v0.3.2/types/Quickshell.Io/Process/)의 signal은 running이 아니면 무시되므로 늦은 started에도 종료 신호를 다시 전달합니다.

non-notifying gate로 시작/종료 publication 직렬화, disable의 영구 폐기, launch timer를 process 요청 이전에 arm, status publication에서 lookupSession 재검증. 중지 후 1초 뒤 여전히 running이면 SIGKILL로 종료를 요청. 다른 세션이나 외부 IME를 종료하지 않으며 기존 opt-in과 revision/owner 계약 유지. #1716 Unicode 경계와 별도.

V8 production 함수 기존 0 pass / 4 fail, 수정 4 pass / 0 fail (65 assertions). Qt 회귀 3개 추가, 실제 Qt/DBus/Fcitx 미실행. 늦은 started fixture는 방어적 모델이며 실제 upstream 프로세스 타이밍 계측이 아닙니다.

추가 리뷰: 중지 deadline은 첫 요청이 소유, 반복 disable/started가 연장하지 않도록 보강. V8 5 tests/67 assertions. API 반환 차이를 제외한 별도 전후 비교: main의 requested=false/running=true 및 retired showStatus=true/revision=1을 재현; 후보는 running=false, status=false/revision=0. 이전의 4개 실패에는 신규 API/fixture 차이도 포함되어 있었으므로 4개 제품 결함 재현으로 해석하지 않습니다.
