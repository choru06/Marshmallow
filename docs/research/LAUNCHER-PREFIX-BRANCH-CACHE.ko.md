# 런처 캐시 분기 검색 — 2026-12-10

기준 `1199a3e6a600bcc38a12ead63092616beeb23bd9`. 기존 createRanker는 최근 16개 결과를 LRU로 유지하지만 직전 uncached 검색의 direct subset만 보유한다. 캐시 hit 뒤 다른 접두사를 입력할 경우 이미 증명된 후보를 잃는다. 해결: 기존 16개 LRU entry의 값에 제한된 direct scan snapshot을 보존. 같은 category, ASCII 단일 단어의 prefix 관계에서만 가장 작은 후보를 사용한다. 과거 결과가 아닌 tierOf의 direct matched rows만 저장한다. typo, compact/acronym, 한국어/키보드 복구는 항상 기존 full index로 처리한다. 비선택적(>1024 rows) snapshot은 추가 저장하지 않아 참조 최대 16×1024개(직전 snapshot은 기존처럼 하나). 새 index 생성 시 새 ranker이며 전역 cache 없음. 기존 결과의 공유 identity, LRU, ordering 유지.

## MIT 비교
[quick-lru](https://github.com/sindresorhus/quick-lru/blob/651b51f02e3bae95918c51d8f4fd4fb5d8effda2/index.js) 및 [MIT license](https://github.com/sindresorhus/quick-lru/blob/651b51f02e3bae95918c51d8f4fd4fb5d8effda2/license) 실제 소스를 확인. 두 generation Map, rotation/promotion은 strict 16-entry 상한과 다르므로 전체 코드를 이식하지 않았다. 기존 프로젝트 Map LRU 구조에 자체 prefix snapshot을 추가; 외부 신규 코드·라이선스·의존성 없음.

## 검증
- tests/test_launcher_logic.js 실제 본문을 V8 Function에서 vm context 및 Node assert/test 대역으로 실행: 기존 67/70 (backspace work expectation 변경 및 신규 두 work regression RED), 후보 70/70, 8595 assertions. Node runner/Qt 미실행.
- 5006개 앱, category/한글/복구/IME/분기 포함 1600 seeded queries: 기준 ranker, 후보 ranker, stateless ranked 순서·tier·ID 완전 일치.
- 분기 시퀀스 tierOf calls 38175→15708. 21 paired samples (2 warmups), 10 fresh ranker sequences/sample, V8 Date.now 1ms resolution. 결과 검사는 타이밍 밖에서 수행. p50/p95(ms), 기존→후보: branch 227/257→167/205; selective 33/38→33/46; broad 107/132→106/124; miss 126/146→131/144. Raw `{"branch":[[233,231,227,228,245,301,235,202,209,211,251,246,214,208,202,257,196,205,194,209,230],[163,174,186,178,172,209,182,150,167,151,168,172,164,176,159,151,167,205,148,155,148]],"selective":[[31,33,38,35,34,31,34,30,35,31,30,30,35,36,33,33,32,38,36,32,33],[31,46,51,34,31,31,33,32,29,29,32,31,35,41,33,33,33,34,42,40,39]],"broad":[[128,107,95,109,97,102,118,121,108,97,100,89,93,140,112,107,101,125,132,107,95],[100,110,95,96,137,95,106,110,104,119,108,110,105,92,120,103,123,117,93,99,124]],"miss":[[140,140,122,124,126,133,125,122,134,124,125,126,124,126,127,146,151,127,122,125,123],[154,140,136,130,122,131,122,125,131,126,132,144,133,122,134,138,142,135,120,124,127]]}`.
- 합성 catalog, JS 검색 경로만 측정. UI/Qt frame time 및 실제 앱 설치 수의 일반화 아님.
- 재현 `node --test tests/test_launcher_logic.js`. CI와 전체 checkout은 별도 검증 필요.
