# RSS/Atom HTTP chunk framing
기준 a71d92b0f9588771014f91f1316386182dcb86b1. CPython HTTPResponse는 chunk 뒤 2바이트를 검증하지 않고 버리며, 마지막 trailer의 EOF를 정상 종료로 취급한다. 실제 XML payload가 온전해도 HTTP framing이 실패한 관측이 parse/merge에 전달될 수 있다. FeedResponse로 chunk size CRLF/hex, chunk terminator CRLF, trailer 종료 및 field name/control 검증. 8 KiB line, 64 KiB trailer, 100 fields, 단일 chunk 최대 기존 MAX_FEED. 확장자는 bounded opaque metadata로 처리(전체 extension 문법 검증 아님). 기존 HTTPS/DNS pinning, response deadline 및 전체 body bound 유지. CPython 내부 chunk parser hook에 의존하므로 지원 Python 버전 CI 필요.

로컬 CPython 3.13.5에서 실제 원본 http.client.HTTPResponse와 신규 클래스 추출본 비교: malformed 7종과 trailer limit 3종을 원본이 정상 body로 수락, 후보 모두 거절. 실제 Unix socketpair 정상/불완전 종료 및 valid multi-chunk/extensions/trailer 포함 4 tests 통과. 로컬 fixture MAX_FEED 2MiB였으며 production은 기존 1MiB; 별도 production limit 테스트와 fetch/parser 경계 통합 시험을 PR에 포함(전체 checkout CI에서 확인 필요). 공개 인터넷 및 TLS 실측 아님.

재현: python3 -B -m unittest apps.native.tests.test_reader_chunk_framing
