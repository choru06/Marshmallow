# Plasma capability 병렬 조회

main 7373bd965ca6d25c1b6d30fff8d37e69c221685d. 기존에는 kglobalaccel shortcutNames와 KWin Scripting introspection을 순차로 호출했다. 서로 다른 서비스/객체의 읽기 전용 조회로, pairing 한 작업을 worker에서 실행하고 기존 caller에서 shortcut, 파일 검사, capture 조회를 진행한다. worker는 반환/오류 전에 join한다. 기존 timeout, --auto-start=no, pending 상태 순서, malformed reply 및 feature 정책을 유지한다. logout/reboot/shutdown은 동일한 서비스 파일 확인을 한 번 공유한다. 실제 동작 권한 재검증은 변경하지 않는다.

## 로컬 비교

Python 3.13.5, 실제 bridge.py Plasma 분기 원본(1846자 UTF-16 FNV-1a 56508a07), 후보(2360자 bf52d267)와 출력/DBus/단축키/pairing/설정/캡처 함수 발췌 실행. Linux 임시 파일시스템 및 실제 subprocess로 독립 fake busctl 호출, 101쌍 교차 반복, 3회 warm-up, ms nearest-rank. 실제 KWin이 아니다. 매 호출 결과 완전 동등.

| fake busctl 지연(각각) | 기존 p50/p95/p99 | 후보 p50/p95/p99 |
| --- | --- | --- |
| 0ms | 3.075 / 3.571 / 3.733 | 2.136 / 3.297 / 3.315 |
| 20ms | 43.855 / 44.655 / 45.359 | 22.651 / 23.087 / 23.789 |

32개 성공/실패/보류/서비스 파일 유무 조합 결과 일치. barrier 동시성 검증 baseline RED → candidate GREEN. 신규 테스트는 전체 checkout에서 실행해야 하며 실제 Qt/Wayland/물리 장치와 부팅 전체 p99는 미검증.

```sh
git show 7373bd965ca6d25c1b6d30fff8d37e69c221685d:companion-shell/bridge.py > /tmp/mm-bridge-base.py
python3 -B tests/test_bridge_helpers.py
python3 -B tests/test_bridge_protocol.py
python3 -B tests/benchmark_plasma_capabilities.py --baseline /tmp/mm-bridge-base.py --candidate companion-shell/bridge.py
```
