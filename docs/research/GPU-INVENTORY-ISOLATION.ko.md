# 혼합 GPU 계측의 실패 및 장치 세대 격리
기준 8c1df618aee53ad01af8330087ff28e29db6db86. 기존 optional query 중 한 worker가 OSError/ValueError/RuntimeError를 발생시키면 read_gpus 전체가 실패하고 _resource_values는 모든 GPU inventory를 unavailable로 바꾼다. 또 Intel query는 자체적으로 내부 장치 수명을 검증하지만, inventory 최초 조회와 worker의 조회 사이에는 동일한 card 이름이 다른 장치를 가리킬 수 있다.

예상된 계측 오류만 해당 reader 단위에서 None으로 처리, 다른 장치의 실제 결과 및 기본 inventory 유지. Intel 최초 장치 경로/dev/inode/vendor/product/driver 관측을 기록하고 모든 선택 worker 종료 후 재검증한다. 불일치 시 optional 수치와 intelSampled를 공개하지 않는다. 기본 GPU inventory 조회 경로에는 추가 worker 및 Intel identity 조회 없음. GPU status ok는 inventory 성공이며 모든 선택 계측 성공을 의미하지 않는다. 재검증은 atomic snapshot이나 ABA 방지 보장이 아니며 기본 clock/AMD inventory 자체의 경합은 별도. 예외 종류가 다른 프로그래밍 오류는 전파한다.

Linux 컨테이너에서 실제 read_gpus 및 identity helper 추출본(FNV-1a UTF-16 기준 9935add3, 후보 da9a6e7d, helper 포함 78df89bb), 임시 sysfs 구조와 실제 symlink 교체/driver rebind, 실제 worker 동기화 및 reader 오류 주입. 5 tests: baseline 2 failures + 10 errors (9 혼합 예외, 1 single, 2 교체), candidate 5/5 통과. 정상 혼합 결과 baseline/candidate 동일. 실제 GPU ioctl, Qt 및 전체 저장소 CI는 미검증. 성능 향상 수치 주장 없음. Intel 선택 계측에만 추가 stat/metadata 읽기; 장치 cap(4) 유지.
기존 failure propagation 기대값은 명시적 부분 성공 계약으로 수정했다. #1369는 ProcessResourceSampler 시작 시점, #1297은 선택 프로세스별 계측; 같은 모듈 통합 후 회귀 테스트 필요.

```sh
python3 -B -m unittest apps.native.tests.test_process_gpu_inventory_isolation apps.native.tests.test_process_resources
```
