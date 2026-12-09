# Sugar Relay — 모션 종료의 실행 소유권

기준 main 91080aca64e8e56641834fd1c80b22386376eee2. 공용 KineticDriver는 자연 종료의 phase==1과 finished에서 같은 최종 pose를 두 번 발행했다. running=false를 관찰한 콜백이 새 애니메이션을 시작하면 기존 stop/finished가 새 plans를 비우거나 새 pose를 강제로 완료할 수 있었다. 독·시트·창 전환에서 중단 연속성의 전제인 현재 실행의 소유권이 깨지는 문제다.

- raw Qt clock.running 대신 논리 running을 기존 plans의 종료/폐기와 함께 발행한다. 이전 stop의 property publication으로 재진입하면 generation 검사로 이전 요청의 쓰기를 폐기한다.
- terminal phase는 기존 clock 세대에 귀속하고 종료 signal에서 한 번만 샘플링한다. 새 실행은 오래된 finish를 무시한다. zero-duration은 이전처럼 정확한 목표값을 즉시 샘플링한다.
- 기존 Motion.samplePlan, velocity, 곡선, duration, rate, 단일 finite clock 및 사용자 설정을 유지한다. 추가 clock, 타이머, 노드, 효과 없음.
- actual QML JS 함수에 동기 notify/clock 대역을 연결한 RED/GREEN: baseline 1/5, candidate 5/5 (22 assertions). 실제 Qt 테스트와는 구분한다.
- 기존 motion suite에 실제 QML terminal 단일 발행, stop 및 자연 종료 running observer 재시작, terminal sampled 재시작의 회귀를 추가했다. Qt/Wayland 런타임이 현재 환경에 없어 CI 전 통과 주장하지 않는다.
- [Qt Animation](https://doc.qt.io/qt-6/qml-qtquick-animation.html), 기존 HIG Motion의 중단 연속성과 수명주기 계약 참고. 새 시각 디자인이 아니라 기존 탄성 및 전환의 정확도를 복구한다.
