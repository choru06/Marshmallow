# stb_image Paeth threshold 이식
기준 16a4d8c568bd56edc8df0052e80f53591b2b710f, 2026-12-09. Upstream [stb_image.h](
https://github.com/nothings/stb/blob/5c205738c191bcb0abc65c4febfa9bd25ff35234/stb_image.h#L4657-L4668), Git blob 9eedabedc45b3e6fd88fae6f14a160b4d53272ec. [LICENSE](https://github.com/nothings/stb/blob/5c205738c191bcb0abc65c4febfa9bd25ff35234/LICENSE), blob a77ae91f3ec0abb0028c9d9bd8d34d880b454d38, 선택 A MIT, Copyright (c) 2017 Sean Barrett. 원본 5개 C 정수 연산을 Python inline branch로 번역, 기존 bounded decoder에 통합, 라이선스 원문은 배포 .py 파일 내 고지. 전체 C decoder나 외부 dependency는 가져오지 않음.

기존 3×abs 및 거리 비교를 threshold+lo/hi 선택으로 바꾼다. PNG spec tie order 포함 exact, 기존 32MiB slow-filter budget, 8-bit 지원, CRC/chunk/cancellation, alpha/box 등 불변. 현재 main의 #1573(별도 box averaging PR)과 변경 파일 겹치지 않음.

CPython 3.13.5 Linux 실제 전체 stream_png_preview 모듈 원본/후보 FNV-1a 813a1be9/14905aac(license comment 추가 전), BoxSampler 202418ee, files_preview의 3개 상수만 fixture. Exhaustive scalar 16,777,216 triples 일치. 실제 PNG stream 3/3 tests: 72개의 tie/boundary fixture, 4 channel×3 patterns×2 sampling, limit/cancel. 2048×128 RGBA Paeth-filtered synthetic input 11쌍 AB/BA, p50/max ms:
- random 273.158/310.717→241.024/252.970
- smooth 169.936/173.345→141.303/146.839
- mixed 399.907/405.688→348.267/359.516
모든 complete output tuple byte-equivalent. 실제 GUI 지연, 8K real-world texture, peak RSS는 미측정. 전체 checkout/Qt/CI 미검증.

재현:
python3 -B -m unittest apps.native.tests.test_files_png_paeth
git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:apps/native/files_png_preview.py >/tmp/mm-png-base.py
python3 -B -m apps.native.tests.benchmark_files_png_paeth --baseline /tmp/mm-png-base.py --exhaustive
