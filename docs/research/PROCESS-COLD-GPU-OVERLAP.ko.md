# 시스템 모니터 선택 GPU 계측의 초기 스캔 직렬화 제거
기준 main 8c1df618aee53ad01af8330087ff28e29db6db86. 기존 ProcessResourceSampler는 stale/cold baseline의 첫 CPU/process scan 이후에 GPU worker를 실행했다. 첫 스캔 동안 독립적인 NVIDIA/Intel 읽기가 대기한다. 새 경로는 explicit GPU에서만 동일 worker 한 개를 앞당겨 시작하고 CPU baseline을 기존 소유 thread에 유지한다. CPU 두 scan 및 350ms 구간, warm reuse, 실패 시 baseline 폐기, GPU worker join, 결과 데이터 스키마를 유지한다. 기본 refresh에는 worker를 만들지 않는다. 초기 CPU 실패 시에도 이미 시작한 GPU가 끝날 때까지 join한다. GPU와 CPU의 관측은 원래도 동시에 수집하는 별개 관측이며 이 변경으로 동시 물리 샘플임을 주장하지 않는다.

## 검증
Linux 컨테이너에서 실제 ProcessResourceSampler class 추출본을 실행했다. 기존 3 tests 중 2개 실패(GPU 시작 순서, 첫 CPU 실패 시 GPU 수명); 후보 3개 통과. 실제 thread/시간과 제어된 I/O delay를 사용한 5쌍 교대 측정, p50 ms:
- scan 50ms, GPU 650ms: 700.87→650.58.
- scan 150ms, GPU 800ms: 950.80→800.51.
- scan 250ms, GPU 900ms: 1150.84→900.57.
동일 GPU 결과 확인. 이는 스케줄링 모델의 실제 실행 시간이며 물리 GPU/DRM ioctl, 실제 /proc scan, Qt UI/전력 수치가 아니다.

```sh
python3 -B -m unittest apps.native.tests.test_process_resources
python3 -B apps/native/tests/benchmark_process_cold_gpu.py --baseline /path/to/main --candidate /path/to/candidate
```
실기기 GPU/Qt와 전체 CI 미검증. 기존 #1297은 선택 프로세스 DRM/NVIDIA 실패 격리, #1234는 host future delivery이며 이 PR은 resource sampler의 독립 worker 시작 시점 개선.
