# Text transforms — duplicate keys and bounded preview
기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 동일 원본 문자열은 NFC/casefold·숫자 run·padding·원본 tie 모두 동일하므로 한 번만 정렬하고 multiplicity만큼 복원할 수 있다. 128줄 이상에서 64개 균등 표본 중 고유값 48개 이하일 때만 counts map을 구축한다. 일반 unique 입력은 기존 경로. 오판하더라도 출력에는 영향 없음. 미리보기의 regex는 2000 UTF-16 unit + CRLF 확인용 1 unit까지만 실행. 최종 surrogate/CRLF 보호와 20개 줄바꿈 계약 유지. 외부 코드/의존성 추가 없음.
## 검증
격리 V8에서 production 원본과 후보를 실행. 새 테스트 RED 2 fail → GREEN 4/4. 5000개 자연 정렬 case와 10000개 경계 preview case exact; 중복 정렬 normalize 12000→4회. preview regex 입력 최대 2001 unit. 5 paired samples/warmup, Date.now ms, checksum equality. 아래 수치는 산술/문자열 처리 벤치이며 전체 GUI/렌더링은 아니다. 작은 입력과 일반 고유/혼합 중복 입력의 비용도 기록한다. Node API 대역으로 테스트 본문을 실행했으며 전체 Node/Qt CI는 대기.
```json
[
  {
    "method": "naturalLineSort",
    "name": "duplicate-heavy",
    "n": 12000,
    "reps": 35,
    "pairs": [
      [
        1665,
        46
      ],
      [
        1696,
        48
      ],
      [
        1647,
        46
      ],
      [
        1686,
        43
      ],
      [
        1689,
        46
      ]
    ],
    "median": [
      1686,
      46
    ]
  },
  {
    "method": "naturalLineSort",
    "name": "blank-heavy",
    "n": 60000,
    "reps": 12,
    "pairs": [
      [
        1358,
        81
      ],
      [
        1334,
        82
      ],
      [
        1347,
        74
      ],
      [
        1380,
        68
      ],
      [
        1456,
        71
      ]
    ],
    "median": [
      1358,
      74
    ]
  },
  {
    "method": "naturalLineSort",
    "name": "unique",
    "n": 5000,
    "reps": 35,
    "pairs": [
      [
        406,
        386
      ],
      [
        436,
        382
      ],
      [
        417,
        445
      ],
      [
        414,
        411
      ],
      [
        408,
        431
      ]
    ],
    "median": [
      414,
      411
    ]
  },
  {
    "method": "naturalLineSort",
    "name": "shuffled-unique",
    "n": 5000,
    "reps": 35,
    "pairs": [
      [
        835,
        800
      ],
      [
        861,
        871
      ],
      [
        827,
        846
      ],
      [
        844,
        840
      ],
      [
        896,
        823
      ]
    ],
    "median": [
      844,
      840
    ]
  },
  {
    "method": "naturalLineSort",
    "name": "moderate",
    "n": 5000,
    "reps": 35,
    "pairs": [
      [
        866,
        884
      ],
      [
        835,
        866
      ],
      [
        882,
        912
      ],
      [
        897,
        877
      ],
      [
        859,
        890
      ]
    ],
    "median": [
      866,
      884
    ]
  },
  {
    "method": "naturalLineSort",
    "name": "small",
    "n": 50,
    "reps": 2000,
    "pairs": [
      [
        315,
        307
      ],
      [
        311,
        325
      ],
      [
        315,
        353
      ],
      [
        321,
        338
      ],
      [
        340,
        324
      ]
    ],
    "median": [
      315,
      325
    ]
  },
  {
    "method": "previewText",
    "name": "no-break",
    "n": 100000,
    "reps": 10000,
    "pairs": [
      [
        815,
        18
      ],
      [
        817,
        18
      ],
      [
        808,
        19
      ],
      [
        877,
        19
      ],
      [
        838,
        21
      ]
    ],
    "median": [
      817,
      19
    ]
  },
  {
    "method": "previewText",
    "name": "far-break",
    "n": 100000,
    "reps": 10000,
    "pairs": [
      [
        802,
        18
      ],
      [
        805,
        20
      ],
      [
        799,
        21
      ],
      [
        792,
        21
      ],
      [
        834,
        18
      ]
    ],
    "median": [
      802,
      20
    ]
  },
  {
    "method": "previewText",
    "name": "short",
    "n": 7,
    "reps": 100000,
    "pairs": [
      [
        30,
        31
      ],
      [
        29,
        33
      ],
      [
        30,
        32
      ],
      [
        32,
        34
      ],
      [
        33,
        33
      ]
    ],
    "median": [
      30,
      33
    ]
  },
  {
    "method": "previewText",
    "name": "many-breaks",
    "n": 100000,
    "reps": 10000,
    "pairs": [
      [
        21,
        22
      ],
      [
        24,
        23
      ],
      [
        19,
        28
      ],
      [
        20,
        24
      ],
      [
        23,
        23
      ]
    ],
    "median": [
      21,
      23
    ]
  }
]
```
```sh
git show 6e0fc25924f6a6250a04f371ccce7c80951d0bc1:companion-shell/TextTools.js >/tmp/text-baseline.js
node --test tests/test_text_work.js tests/test_text_tools.js
node tests/benchmark_text_work.js /tmp/text-baseline.js
```
