# 기본 오디오 장치 생명주기 확인

## 문제와 설계
기존 VolumeState는 default QObject가 남아 있으면 provider/graph가 사라져도 ready 상태로 쓰기를 허용했다. 확인 시점의 객체 일치만 검사하므로 A-B-A 전환 또는 재연결 이후 오래된 요청을 성공으로 오인할 수 있다. 기본 장치의 ready를 provider와 live graph에 결합하고, 각 방향의 default/ready/선택 시작 이벤트에서 세대를 갱신한다. setter 호출 전 세대를 캡처해 동기 reentrancy에서도 새 세대를 빌리지 못하게 한다. 입력/출력 독립성, virtual device 포함 기존 graph 필터, 관측된 필드만 확인하는 동작을 보존한다.

## 검증
실제 production 함수 및 binding 표현식 기반 V8 회귀: main 0 pass/3 fail, 변경 3 pass/0 fail, 12 assertions. QML 신호는 모형이며 실제 Qt 회귀도 추가했다. Qt/PipeWire 실환경 실행은 아직 불가. 전체 CI 및 장치 hotplug 검증 필요.