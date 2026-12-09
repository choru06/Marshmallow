# 탐색 Unicode 입력 계약 통합

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. Rust [str::split_whitespace](https://doc.rust-lang.org/std/primitive.str.html#method.split_whitespace), [char::is_control](https://doc.rust-lang.org/std/primitive.char.html#method.is_control), Qt [QString](https://doc.qt.io/qt-6/qstring.html) 및 [TextInput](https://doc.qt.io/qt-6/qml-qtquick-textinput.html). 기존 #1414는 클릭 의도, #1415는 compositor 검색 정렬; 이 변경은 입력/argv/응답 일치 계약입니다.

JS trim/\\s는 FEFF를 공백으로 보지만 Rust는 그렇지 않습니다. 고립 surrogate는 UTF-8에서 원래 값을 잃고, 128 UTF-16 단위는 128 Unicode scalar와 다릅니다. WindowSearchLogic의 scalar 검사와 Unicode White_Space 토큰 분리를 3개 탐색 표면에 공유하고 raw query를 요청/응답 비교에 유지합니다. 필드는 최대 256 UTF-16 단위, 실제 CLI는 기존 128 scalar/8 token 제한. 기존 진입 openQuery의 128 scalar 절단 계약 및 IME gate 유지. 로컬 ranking 알고리즘 자체는 변경하지 않습니다. 새로운 파일/런타임 의존성 없음(문서 제외).

V8 실제 JS 함수 전후 150 검사: 불일치 12→0. 기존 3개 Node 테스트 본문을 V8 assertion/loader 대역에서 실행: 13 테스트, 169 assertion 통과. 실제 Node runner, QML/Qt, Rust/실기기 검증은 미실행. 기존 CI에 포함된 테스트 확장. 실제 IME와 surrogate 경계, 복사 붙여넣기 및 기존 #1414 통합 확인 필요.
