# MIT Gregorian 정수 변환 도입

기준 `16a4d8c568bd56edc8df0052e80f53591b2b710f`, 2026-12-09. `CivilDate.js`는 달력, D-day, 날짜 계산기의 공통 civil serial 변환을 JS Date 객체 생성으로 처리했다. [Howard Hinnant/date v3.0.3](https://github.com/HowardHinnant/date/blob/5bdb7e6f31fac909c090a46dbd9fea27b6e609a4/include/date/date.h)의 `year_month_day::to_days`, `from_days`는 400년 단위 Gregorian era와 March-based 월 계산으로 O(1) 정수 연산을 제공한다. 해당 헤더의 MIT 전문과 여섯 copyright 고지를 그대로 동봉했다. C++ unsigned cast/division을 명시적 Math.floor로 변환하고, 공개 날짜 범위 밖 serial을 계산 전에 거부했다. local Date, time-zone/DST 기능은 바꾸지 않는다. 의존성, 새 캐시, 외부 API 없음.

## 검증

기준 JS 전체 및 후보 JS 전체를 V8에서 실행. 기준 변환 두 호출은 Date 객체 2개를 생성, 후보 0개. 0001-01-01..9999-12-31의 모든 3,652,059 날짜에서 양방향 결과를 기존 production 코드와 비교하여 완전 일치(7,304,118 방향 비교). 잘못된 serial도 기존과 일치. 기존 날짜 테스트 본문 2153개 단언 통과. 신규 회귀 RED 1 fail/1 pass → GREEN 2/2 (V8 Node API 대역, 실제 Node 전체 suite 아님). 벤치마크는 4,000개 serial × 40 반복, 160,000 왕복/표본, 7 AB/BA 쌍, 한 차례 warmup, Date.now 밀리초. 동일 checksum. 원시 쌍: (213,153),(190,205),(188,147),(192,149),(178,151),(189,145),(188,150). p50 189→150 ms (1.26×), 최대 213→205 ms. 후보 1회 느린 결과 포함. 합성 V8 숫자이며 QV4/Qt/UI latency/전력 효과를 주장하지 않는다.

```sh
git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:companion-shell/CivilDate.js >/tmp/civil-old.js
node --test tests/test_civil_conversion.js tests/test_date_math.js
node tests/benchmark_civil_conversion.js /tmp/civil-old.js
node --test tests/test_*.js
python3 -B tests/shell_components.py --require-runtime
```

Git checkout DNS 실패. 전체 Node/Qt 검증은 CI 게이트로 남겨 둔다.
