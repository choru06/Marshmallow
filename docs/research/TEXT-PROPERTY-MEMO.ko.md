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
