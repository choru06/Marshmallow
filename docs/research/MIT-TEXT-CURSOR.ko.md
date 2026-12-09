# MIT UTF-16 cursor — 텍스트 통계의 불필요한 문자열 순회 제거

기준 `16a4d8c568bd56edc8df0052e80f53591b2b710f`. [unicode-segmenter](https://github.com/cometkim/unicode-segmenter/blob/5d3c7380a85bf518cb9937427926c27a2159313d/src/grapheme.js) MIT `countGraphemes`의 UTF-16 cursor와 codePointAt 기반 전진을 `TextTools.scan`, `utf8Bytes`에 적용. 원래 Unicode 16 범위, GB 규칙, 페이지/memo cache, ASCII·한글 fast path, 공개 반환값 유지. 비ASCII 공백은 ECMAScript \s의 정확한 숫자 집합으로 비교(U+0085 제외, FEFF 포함). UTF-16 lone surrogate 처리 및 UTF-8 3byte 계약 유지. Unicode 17 데이터나 state machine은 들여오지 않음. MIT 전문과 원본/커밋 고지 동봉. 의존성 0.

## 검증

기준/후보 production V8에서 15,000 seeded mixed/surrogate/임의 code point 입력의 5개 통계 및 utf8Bytes 일치. 전체 Unicode code point 공간(0..10FFFF, surrogate 포함) 공백 판정 \s와 일치. ICU 76.1의 [Unicode 16 GraphemeBreakTest](https://github.com/unicode-org/icu/blob/release-76-1/icu4c/source/test/testdata/GraphemeBreakTest.txt) 1,187개 baseline/candidate 모두 통과 (테스트 데이터 재배포 없음). 신규 RED 1 fail(문자열 iterator 2회)→GREEN 3/3. 기존 TextTools/Hangul 테스트 본문 41920개 단언 통과. V8 Node API 대역 및 독립 byte-length oracle; 실제 Node/Qt 전체 실행 아님.

| 5 paired AB/BA median | 기존 ms | 후보 ms |
|---|---:|---:|
| simple ASCII/Hangul, 42k UTF-16 ×45 | 172 | 173 |
| mixed 60k ×45 | 1060 | 951 |
| multilingual 96k ×45 | 2489 | 2306 |
| emoji 69k ×45 | 1191 | 1041 |
| byte-only 100k ×300 | 1864 | 1542 |

원시 pairs: simple (170,175),(172,187),(170,171),(174,169),(186,173); mixed (976,951),(1060,880),(1022,968),(1067,921),(1156,991); multilingual (2423,2158),(2489,2184),(2557,2311),(2619,2369),(2444,2306); emoji (1142,1068),(1249,1041),(1326,1224),(1191,1021),(1157,1019); bytes (1728,1583),(1887,1585),(2003,1536),(1775,1542),(1864,1508). One warmup per path, Date.now ms, checksum exact. Simple unchanged code; timing difference noise. No claim about QV4 or GUI latency, FPS, memory/energy. 

```sh
git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:companion-shell/TextTools.js >/tmp/text-old.js
node --test tests/test_text_cursor.js tests/test_text_tools.js tests/test_text_tools_hangul.js tests/test_text_unicode_pages.js
node tests/benchmark_text_cursor.js /tmp/text-old.js
```

전체 checkout DNS 실패. 전체 Node/Qt CI 전 draft.
