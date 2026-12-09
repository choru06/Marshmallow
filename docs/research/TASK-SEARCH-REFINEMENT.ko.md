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
