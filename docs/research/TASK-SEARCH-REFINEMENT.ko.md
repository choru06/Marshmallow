# Task search — same-class refinement
기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 기존 immutable snapshot의 정규화 record를 재사용하지만 매 키 입력마다 모든 record를 다시 확인한다. 이전 literal/fuzzy 각 term이 현재 동일 class의 term에 포함될 때에만 이전 매칭 record로 범위를 좁힌다. 특히 단일 초성에서 두 글자 fuzzy로 바뀔 때 class가 바뀌므로 전체 검색한다. 이전 record와 현재 record는 동일 snapshot 내부 참조이며 반환 리스트와 별개다. 새로운 snapshot에서는 모두 폐기한다. 외부 코드·의존성 추가 없음.
## 검증
실제 production JS baseline/candidate 및 LauncherLogic을 V8에서 로드, 신규 RED 1 fail → GREEN 3/3. 25,000 seeded query transitions, identity/order exact; mixed normalization, fuzzy/class transition, blank, replacement, output mutation. 기존 regression [{"p":"tests/test_tasks_logic.js","pass":14,"fail":[],"checks":171},{"p":"tests/test_task_search_cost.js","pass":2,"fail":[],"checks":147}]. Node API 최소 대역 사용, 실제 Qt/전체 CI 미실행.
5 paired A/B, Date.now ms, 100 warmup sequences, 700 repetitions, checksum equal:
```json
[
  {
    "name": "typing",
    "calls": 15400,
    "pairs": [
      [
        323,
        225
      ],
      [
        320,
        233
      ],
      [
        335,
        242
      ],
      [
        351,
        236
      ],
      [
        339,
        245
      ]
    ],
    "median": [
      335,
      236
    ]
  },
  {
    "name": "unrelated",
    "calls": 8400,
    "pairs": [
      [
        258,
        279
      ],
      [
        243,
        267
      ],
      [
        247,
        288
      ],
      [
        245,
        296
      ],
      [
        256,
        261
      ]
    ],
    "median": [
      247,
      279
    ]
  },
  {
    "name": "broad",
    "calls": 4200,
    "pairs": [
      [
        142,
        151
      ],
      [
        163,
        194
      ],
      [
        151,
        177
      ],
      [
        160,
        146
      ],
      [
        140,
        153
      ]
    ],
    "median": [
      151,
      153
    ]
  }
]
```
```sh
git show 6e0fc25924f6a6250a04f371ccce7c80951d0bc1:companion-shell/TasksLogic.js >/tmp/tasks-baseline.js
node --test tests/test_task_refinement.js tests/test_tasks_logic.js tests/test_task_search_cost.js
node tests/benchmark_task_refinement.js /tmp/tasks-baseline.js
```

## 후속 개선
같은 정규화 검색어는 결과 배열만 새로 반환하며 record 재순회를 제거. 이전 결과가 전체의 절반 이하인 경우에만 후보 축소, 두 개의 결과 배열 중복 구축을 없애고 nested closure 제거. 신규 4/4, 기존 후보에서 반복 검색 테스트 RED 확인. 7 paired samples (이전 5 paired와 별도 실행):
```json
[
  {
    "name": "typing",
    "calls": 15400,
    "pairs": [
      [
        326,
        228
      ],
      [
        341,
        218
      ],
      [
        347,
        226
      ],
      [
        313,
        210
      ],
      [
        299,
        216
      ],
      [
        308,
        204
      ],
      [
        322,
        209
      ]
    ],
    "median": [
      322,
      216
    ]
  },
  {
    "name": "unrelated",
    "calls": 8400,
    "pairs": [
      [
        240,
        257
      ],
      [
        242,
        253
      ],
      [
        237,
        253
      ],
      [
        244,
        248
      ],
      [
        238,
        244
      ],
      [
        260,
        248
      ],
      [
        236,
        271
      ]
    ],
    "median": [
      240,
      253
    ]
  },
  {
    "name": "repeated",
    "calls": 4200,
    "pairs": [
      [
        86,
        48
      ],
      [
        86,
        36
      ],
      [
        85,
        39
      ],
      [
        88,
        58
      ],
      [
        78,
        41
      ],
      [
        80,
        41
      ],
      [
        80,
        37
      ]
    ],
    "median": [
      85,
      41
    ]
  },
  {
    "name": "broad",
    "calls": 4200,
    "pairs": [
      [
        139,
        142
      ],
      [
        130,
        144
      ],
      [
        134,
        143
      ],
      [
        138,
        152
      ],
      [
        143,
        161
      ],
      [
        129,
        139
      ],
      [
        129,
        148
      ]
    ],
    "median": [
      134,
      144
    ]
  }
]
```
비연속 검색 비용과 broad case도 포함했다. 실제 QML/GUI 성능을 의미하지 않는다.
