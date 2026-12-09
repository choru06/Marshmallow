# PNG binary alpha — exact packed-lane reduction

기준: `da4bce187ead90236a5bd12cf4e152bbd63aafb8`, 원본 blob `457709965dbdd6012a30b06512eb7a0fc7c45237`.
후보 blob: `1a4ef319ad79eb15527cc5fbc110bc6eb2fdea6f`.

## 원인 및 범위
0/255 알파만 있는 대형 균일 폭 strip은 일반 가중합 대신 불투명 표본만 더하고 표본 수로 나눌 수 있다. 기존 uniform-alpha 정수 lane 경로를 확장한다. 모든 알파의 이진성을 검증하고, 하나라도 중간값이면 기존 weighted gather 경로로 돌아간다. 완전 투명 bin은 원래 hidden RGB/gray 평균을 유지한다. 8×16×255=32640으로 16비트 lane 간 carry가 발생하지 않는다. 바이트 순서를 명시적으로 변환하며 신규 의존성/외부 코드를 추가하지 않는다. 이미 지원하는 균일 폭 1~8, 높이 2~16, 256개 이상의 bin에만 적용한다.

## 검증
실제 CPython 3.13.5, Git blob 일치 확인 후 로컬 실행. 새 테스트 3개 중 경로 확인 테스트는 baseline에서 의도대로 실패하고 candidate에서 통과했다. 독립 scalar oracle과 960개 조합 비교, 마지막 row의 127 alpha fallback 확인. 기존 lane 테스트 4개 포함 7/7 통과 (6.706초). 이전 일반 8-bit alpha bitplane 실험은 이점이 없어 제외했다.

| strip (bin count × bin width × height) | alpha/channel | 기존 ms | 개선 ms | 배율 |
|---|---|---:|---:|---:|
| 1024×8×8 | random RGBA binary | 4.604 | 2.846 | 1.62 |
| 1024×8×16 | block RGBA binary | 7.319 | 3.833 | 1.91 |
| 1024×8×8 | gray+alpha binary | 2.337 | 1.980 | 1.18 |
| 1024×8×8 | sparse RGBA binary | 4.264 | 2.444 | 1.74 |
| 1024×8×8 | fractional RGBA | 4.254 | 4.227 | 1.01 |
| 256×2×2 | RGBA binary | 0.319 | 0.162 | 1.96 |

7 paired samples, alternating A/B order, 20 repetitions/sample, 2 warmups. Median per strip. Benchmark verifies byte equality. Strip-level only; no full PNG codec, Qt, GPU, or application responsiveness claim. Repository checkout was unavailable (DNS), so full CI remains necessary.

```sh
git show da4bce187ead90236a5bd12cf4e152bbd63aafb8:apps/native/files_png_box.py > /tmp/box-baseline.py
python -m unittest discover -s apps/native/tests -p 'test_png_box*.py' -v
python tests/benchmark_png_binary_alpha.py /tmp/box-baseline.py
```

## 실제 bounded PNG decoder 후속 검증

원본 `files_png_preview.py` blob `7d9189a488356871ce3f212ac62fdb0e9f7b727a` 일치 확인. 로컬 최소 모듈 환경에서 의존하는 `files_preview.py`의 상수 세 개만 원본 값과 동일하게 제공했다. 디코더와 sampler 자체는 실제 소스이며 Qt GUI/전체 checkout은 아니다. 신규 통합 테스트 2/2: RGBA/gray-alpha/fractional scalar pixel oracle, sRGB 유지, progressive nearest publication 및 box refinement 일치. 총 기존·신규 테스트 9개 통과.

| synthetic PNG (filter None, 8-bit) | 기존 ms | 개선 ms | 배율 |
|---|---:|---:|---:|
| 8192×128 RGBA random binary | 111.922 | 82.338 | 1.36 |
| 8192×128 RGBA blocks | 106.423 | 73.913 | 1.44 |
| 4096×128 RGBA sparse | 75.298 | 57.261 | 1.32 |
| 4096×128 RGBA fractional | 66.084 | 67.688 | 0.976 |
| 8192×128 gray-alpha binary | 56.541 | 47.886 | 1.18 |

각 7 paired samples, 2 warmups, 결과 tuple 전체(인코딩된 PNG 바이트 포함) 일치. 일반 fractional 경로는 약 2.4% 회귀 관측(추가 이진성 검사 및 측정 변동 포함); 정확성은 유지. 실제 앱·GPU·Qt latency와 일반 PNG 전체에 대한 배율을 주장하지 않는다.

```sh
python -m unittest discover -s apps/native/tests -p 'test_png_binary_stream.py' -v
python tests/benchmark_png_binary_stream.py /tmp/box-baseline.py
```
