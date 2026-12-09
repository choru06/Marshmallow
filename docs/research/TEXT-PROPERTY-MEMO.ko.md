# Wave 5B 통합 검증 (2026-12-09)

#1425와 #1431을 길이별로 결합했다. ASCII/완성형 한글은 기존 독립 경로를 유지한다.
복잡한 입력 256~1023 UTF-16 단위는 스캔마다 1024슬롯/4096바이트의 직접 매핑 캐시를 사용한다.
전체 코드 포인트 태그를 확인하므로 충돌 시 다른 문자의 속성을 재사용하지 않는다.
1024단위 이상은 114개 희소 페이지(속성 데이터 29,184바이트와 페이지 배열)를 최초 한 번 구성한다.
긴 스캔은 페이지의 7개 속성 비트를 직접 읽어 반복 범위 검색과 분류 함수 호출을 없앤다.
이때 별도 4 KiB 캐시는 할당하지 않는다. 페이지는 불변 Unicode 속성만 보존하며 입력 문자열과
클러스터 경계 상태는 보존하지 않는다. 짧은 입력은 기존 분류 경로를 유지한다.

단순히 두 PR을 겹친 구현은 VM 경계 호출 비용과 중복 캐시 때문에 일부 입력에서 느렸다.
통합본은 긴 스캔에서 현재/직전 scalar 속성을 직접 읽되 제어문자 우선순위, GB9c,
GB11의 이전 pictograph, Hangul, RI, 공백·줄·바이트 규칙을 유지한다.
두 PR의 원래 검사에 더해 255/256/257/1023/1024/1025/8192단위의 84개 결정적 혼합 입력을
페이지 없는 참조 스캔과 비교한다. 전체 scalar의 7개 속성 일치 검사도 유지한다.

## 실제 Qt 6.12.1 비교

WSL Marshmallow, PySide6 QJSEngine, 각 소스를 독립 엔진에서 실행했다.
2회 준비 후 7회 측정 중앙값(ms/scan), 엔진 순서를 번갈아 측정했다.
모든 결과의 다섯 통계가 같음을 비교했다. diverse는 Python→Qt 전달이 불가능한
고립 surrogate만 U+FFFD로 바꾼 50,000개 scalar 입력이다. UI 프레임 시간 측정은 아니다.

| 입력 | 기준 a71d92b | #1425 캐시 | #1431 페이지 | 통합 |
| --- | ---: | ---: | ---: | ---: |
| mixed | 71.49 | 62.33 | 69.41 | 50.61 |
| jamo | 122.10 | 108.01 | 118.53 | 67.39 |
| indic | 125.39 | 114.15 | 114.38 | 63.41 |
| cjk | 102.78 | 86.13 | 94.69 | 62.23 |
| diverse | 77.17 | 87.52 | 75.84 | 42.30 |

Node v24.23.0에서도 두 PR의 benchmark를 같은 기준 소스와 실행했다.
`benchmark_text_properties.js`의 기준→통합 중앙값(ms/3 scans)은
mixed 180.01→39.77, jamo 414.01→123.51, indic 346.69→79.74,
cjk 200.55→71.90, diverse 206.73→69.61이었다.
ASCII는 0.872→0.880으로 측정 오차 범위였다.
`benchmark_text_unicode_pages.js`의 101회 p50은 mixed 0.762→0.321,
emoji 0.505→0.260, diverse 0.491→0.227, 첫 복잡 입력 0.640→0.327ms였다.
합성 입력/호스트 부하에 의존하는 값이며 모든 입력이나 tail latency의 개선을 보장하지 않는다.

재현 명령(저장소 루트, Bash):

```sh
node tests/benchmark_text_properties.js <(git show a71d92b0f9588771014f91f1316386182dcb86b1:companion-shell/TextTools.js)
node tests/benchmark_text_unicode_pages.js <(git show a71d92b0f9588771014f91f1316386182dcb86b1:companion-shell/TextTools.js)
node --test tests/test_text_tools.js tests/test_text_tools_hangul.js tests/test_text_unicode_pages.js
```

아래는 #1425 단독 구현 당시의 원본 측정 기록이다. 현재 통합 구현 설명과 구분한다.

---

# Bounded Unicode property memoization for live text counts

Base a71d92b0f9588771014f91f1316386182dcb86b1. The complex grapheme scanner repeatedly binary-searches immutable Extend and Indic_Consonant ranges. A long complex scan (>=256 UTF-16 units) uses a local 1024-slot Uint32Array (4096 bytes); each slot encodes the full scalar + 1 and two flags. On collision recompute. No string, normalization, boundary context or user data is retained after the scan; small and ASCII/Hangul-only paths remain unchanged. Other Unicode rules and whitespace/byte/line semantics remain unchanged. The diverse case can be slower because there is no locality.

## Actual V8 comparison
Repository source 00fdb2882c30ac4a9ca99e29609e632ff741a4cb; 3 scans per sample, 5 alternating measured rounds after warmup, milliseconds (Date.now, isolated V8). Fixture is synthetic; no Qt UI timing. All 6 case counts equal, plus 800 randomized mixed strings; two new regression bodies executed in V8 successfully. Raw results:
{
  "ascii": {
    "length": 102000,
    "median": [
      24,
      23
    ],
    "samples": [
      [
        24,
        24,
        23,
        24,
        23
      ],
      [
        24,
        23,
        23,
        23,
        24
      ]
    ]
  },
  "mixed": {
    "length": 108000,
    "median": [
      183,
      146
    ],
    "samples": [
      [
        184,
        184,
        183,
        181,
        183
      ],
      [
        146,
        146,
        146,
        145,
        149
      ]
    ]
  },
  "jamo": {
    "length": 84000,
    "median": [
      464,
      374
    ],
    "samples": [
      [
        474,
        464,
        460,
        465,
        460
      ],
      [
        374,
        375,
        376,
        374,
        374
      ]
    ]
  },
  "indic": {
    "length": 90000,
    "median": [
      484,
      358
    ],
    "samples": [
      [
        460,
        484,
        486,
        478,
        492
      ],
      [
        342,
        358,
        358,
        351,
        365
      ]
    ]
  },
  "cjk": {
    "length": 85000,
    "median": [
      322,
      261
    ],
    "samples": [
      [
        321,
        326,
        324,
        322,
        317
      ],
      [
        261,
        266,
        261,
        259,
        260
      ]
    ]
  },
  "diverse": {
    "length": 96465,
    "median": [
      249,
      262
    ],
    "samples": [
      [
        249,
        246,
        255,
        248,
        250
      ],
      [
        262,
        268,
        273,
        258,
        262
      ]
    ]
  }
}

Reproduce: git show a71d92b0f9588771014f91f1316386182dcb86b1:companion-shell/TextTools.js > /tmp/text-base.js; node tests/benchmark_text_properties.js /tmp/text-base.js; node tests/test_text_tools.js. Full Node/Qt CI pending.
