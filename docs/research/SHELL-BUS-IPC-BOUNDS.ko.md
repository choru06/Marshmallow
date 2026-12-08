# 셸 D-Bus IPC 과부하 및 장애 복구

기준: main `883e71e6f5758ac09d5a8631bea5a609cc133e40`. `org.marshmallow.Shell`의 일곱 메서드는 기존에 호출당 독립 스레드와 `qs ipc` 프로세스를 만들고 결과를 확인하지 않았습니다. 연속 호출 또는 응답하지 않는 셸에서 스레드·프로세스가 누적될 수 있고, 서로 다른 호출 순서로 실행될 수 있습니다. 내부 QML 직접 호출 경로가 아니라 D-Bus 호환 경로의 결함입니다.

## 변경 계약

- 하나의 상주 워커, 하나의 직접 자식 프로세스, 대기 슬롯 최대 8개. 워커가 받은 순서대로 실행하며 동시 D-Bus 호출의 도착 순서 자체를 보장하지는 않습니다.
- 대기 및 실행 공용 기한 3초. 실행 전에 기한이 끝난 요청은 시작하지 않습니다. 실행 중 기한이 끝나면 직접 자식을 종료·회수합니다. 커널에서 중단 불가능한 작업, 직접 자식이 별도 생성한 프로세스, 이미 전달된 QML 동작의 취소까지 보장하지 않습니다.
- 가득 찬 큐는 `org.freedesktop.DBus.Error.LimitsExceeded`, 실행 실패·시간 초과는 `org.freedesktop.DBus.Error.Failed`를 반환합니다. 성공 응답은 기존처럼 빈 본문이지만 이제 CLI 성공 종료를 기다립니다. 실제 화면 표시 또는 잠금 완료를 의미하지 않습니다. 불확실한 토글을 자동 재시도하지 마세요.
- 서비스·객체·메서드 이름과 allowlist, canonical shell.qml 경로, 기존 QML/UI와 직접 잠금 경로는 변경하지 않습니다. D-Bus 잠금 호출도 동일한 큐와 과부하 정책을 적용합니다.
- 정상 호출에서도 직렬화 및 최대 약 10ms의 종료 감지 간격이 추가될 수 있습니다. 이 변경은 무부하의 최소 응답 지연보다는 명령 순서, 장애 격리 및 과부하 시 자원 상한을 우선합니다.

## 검증 방법

```sh
cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml
cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml private_bus_ -- --ignored
```

별도 worktree에서 기준과 변경을 같은 Rust 툴체인·release 프로필로 빌드한 뒤:

```sh
python3 -B tests/benchmark_shell_bus.py --baseline /absolute/path/to/baseline/marshmallow-daemon --candidate /absolute/path/to/candidate/marshmallow-daemon
```

Linux `dbus-run-session`, `busctl`, Python 3 및 /proc 필요. 각 실행은 별도 D-Bus 세션과 임시 shell.qml, 통제된 150ms 합성 qs 프로세스를 사용하므로 실제 데스크톱·잠금을 건드리지 않습니다. 8건 및 32건 동시 요청에서 완료 수, 거절 수, 자식 동시 실행 피크, 데몬 스레드 샘플 피크 및 D-Bus 응답 시간을 각각 출력합니다. 32건 과부하 시 완료 수가 다를 수 있으므로 단순 총시간을 처리량 향상으로 해석하지 않습니다. 실제 Qt/Wayland 렌더링·잠금 확인 및 전력·RSS·strace 측정은 별도입니다.

원본 main의 Runtime recovery and integration CI(47984999325)는 성공했고 Rust 일반 검사 35+50+1건, private bus 24건이 통과했습니다. 해당 결과는 기준 버전이며 본 변경의 실행 결과가 아닙니다. 이 작업 환경에서는 Rust 툴체인과 GitHub 직접 네트워크 접근이 없어 신규 Rust 회귀 테스트와 두 바이너리 전후 측정은 로컬 실행하지 못했습니다. 실제 CI 결과를 확인하기 전 병합하지 않습니다.
