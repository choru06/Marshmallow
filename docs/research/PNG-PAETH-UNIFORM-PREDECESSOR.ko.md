# 균일한 이전 행의 PNG Paeth 복원

## 근거 및 라이선스

- 원본: [stb_image.h, stbi__paeth](https://github.com/nothings/stb/blob/5c205738c191bcb0abc65c4febfa9bd25ff35234/stb_image.h#L4657-L4668), 고정 커밋 `5c205738c191bcb0abc65c4febfa9bd25ff35234`. 해당 파일과 [LICENSE의 Alternative A](https://github.com/nothings/stb/blob/5c205738c191bcb0abc65c4febfa9bd25ff35234/LICENSE)를 재확인했다. MIT, Copyright (c) 2017 Sean Barrett. 기존 배포 파일의 고지를 보존한다.
- 신규 코드는 위 predictor의 수학적 특수화이며 추가 외부 소스나 의존성을 도입하지 않는다. 컴포지터 GPL 영역과 무관하다.

## 알고리즘

Paeth의 예측치 p=a+b-c에서 이전 행의 동일 채널이 모든 픽셀에 걸쳐 균일하면 첫 픽셀 이후 b=c이므로 p=a다. a는 오차 0으로 선택되며, 동률이어도 같은 값이다. 첫 픽셀에서는 a=c=0이므로 b를 사용한다. 첫 픽셀의 residual을 이전 픽셀과 modulo 256으로 합산한 뒤 기존 Sub 복원 함수를 재사용할 수 있다. 나머지 residual이 모두 0이면 첫 픽셀을 반복하는 것으로 충분하다.

전체 이전 행의 정확한 바이트 동일성을 확인한다. 처음 두 픽셀 비교는 불필요한 할당을 줄이는 거부 조건일 뿐, 충분조건이 아니다. 기존 0 residual/0 previous 처리 순서와 nonuniform/average scalar budget, 취소 검사, 스트리밍, 이미지 크기 및 청크 정책을 유지한다.

## 검증

기준 `4b3b9bbfd13fa006c166804aba5b97acb65d2b2f`, 파일 blob `c201cf5bbc107fee12cc49c38065fc1b65c43363`. Python 3.13.5에서 add_bytes, sub_row, consume, feed 실제 소스 구간(4545 ASCII bytes, FNV-1a fa86f0e0)을 추출해 동일한 코드의 전후를 zlib 스트리밍 harness로 실행했다. 주변 PNG container/metadata 처리와 BoxSampler는 harness 대상이 아니다.

| 항목 | 결과 |
| --- | --- |
| 1–4 channels × 5 widths × 25 seeded fixtures, uniform predecessor + arbitrary last row, scalar budget 0 | 기존 500건 거부, 수정 500건 모두 정확 |
| 동일 fixture 기존 unlimited scalar와 비교 | 500/500 exact |
| 첫 두 픽셀만 동일한 nonuniform previous, 양쪽 버전 | 8/8 기존 제한 거부 |
| random rows, filter 0/4 | 8/8 exact parity |
| 4096×2050 RGBA, 1024×513 nearest output, 기본 32 MiB scalar limit | 기존 거부, 수정 정확한 2,101,761 scanline bytes |
| 동일 큰 fixture, 비교용 scalar limit 1 GiB, 3회 교차 측정 | 기존 median 6.616 s, 수정 0.197 s (33.5×) |

Raw times (s): baseline 6.662143, 6.531170, 6.616060; candidate 0.197708, 0.197443, 0.194263. 이는 특수한 합성 입력의 실제 scanline 복원/압축 경로이며 전체 PNG 처리, 실제 앱 또는 임의 이미지의 속도 향상 주장이 아니다.

저장소 기존 Paeth 테스트에 실제 PNG nearest/box 경로의 budget=0 복원 및 nonuniform 거부 회귀 검사를 추가했다. 저장소 전체 clone 환경 제한으로 해당 테스트 파일의 실제 unittest 실행과 전체 CI 결과는 제출 시점에 미확인이다.
