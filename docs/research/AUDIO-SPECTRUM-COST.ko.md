# 실시간 오디오 분석 반복 비용

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 스펙트럼 worker는 24kHz mono PCM의 800 sample/frame, 6×5 Goertzel probe(초당 720,000 recurrence)를 처리한다. 완전 디지털 무음에도 같은 계산을 하고 30Hz 동일 JSON을 전송한다. QML SpectrumState는 동일한 양자화된 frame을 이미 무시하며 heartbeat를 요구하지 않는다.

- 디지털 무음에서 probe 계산을 생략하되 peak/bar decay 동일 유지. nonzero(1 LSB 포함)는 일반 계산.
- 동일 band의 독립 probe를 sample loop 안에 배치해 compiler vectorization을 허용한다. 각 probe의 산술 순서/계수/최대값/스무딩 유지, unsafe/SIMD target 종속 코드 없음.
- 실제 3자리 JSON wire 표현이 직전 성공 publication과 동일하면 write/flush 생략. 초기 프레임·변화 프레임·worker 재실행의 첫 상태 보존. 단, 연속 동일 PCM frame 30개마다 liveness write로 폐쇄된 출력 pipe를 감지한다. 두 64-byte Vec 재사용. 출력 cadence 변경은 내부 QML 소비 경계로 제한.
- 테스트는 기존 process 본문을 그대로 유지한 baseline과 tone/noise/quiet/extrema/decay에서 float bits 비교. 실제 출력 writer에 first/change-only byte equality, write/flush count 확인. 300 silent frame의 300→10 write 및 flush가 목표. stable silence 도중 BrokenPipe가 발생하면 최대 30개의 추가 입력 frame 후 감지하는 회귀를 포함.
- release 모드 CI의 ignored 비교: 동일 프로세스 기준/후보, silence/mixed/active 7회 교차 측정 + 1회 warmup. `cargo test --release --locked --manifest-path companion-shell/standalone/rust/Cargo.toml compare_spectrum_cost -- --ignored --nocapture`.
- 로컬 Rust toolchain 부재; 아직 test/benchmark 미실행. 실제 음원/PipeWire/PulseAudio, CPU/wakeup/전력 측정이 아니며 CI 결과 전 속도 향상 단정하지 않음.
