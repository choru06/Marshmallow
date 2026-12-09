# ZIP 생성 사전 경로 검증 재사용
기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 create_zip은 모든 멤버의 모든 구성 요소를 반복 검증하고 NFC/casefold했다. 기존 extraction의 bounded component cache를 creation preflight에 재사용하고 root key를 캐시에 포함. 원본 path length/depth/component/portable conflict 검사 및 plan order 유지. 캐시 수명은 한 create preflight, 5000 entry manifest 제한 내에서만 보관. 추가 compression/IO 최적화나 보안 계약 변경 아님.

Linux CPython 3.13.5, 실제 _component/_parts와 원래 preflight loop 및 신규 helper 추출본. 500개 seeded randomized path sets 동등(정상/거절 사유), 4/4 tests. 103-entry nested fixture의 component+normalize 호출 각각 406→103. 5000-entry 41쌍 교대 AB/BA, ms p50/p95 flat 24.710/34.942→16.194/26.972, nested 52.120/69.722→18.498/28.257. 합성 이름 preflight 단계만 측정, 전체 archive latency/메모리 개선율 아님. cache는 고유 구성 요소만큼 메모리 추가 사용. 기존 archive CI discovery. 전체 checkout/Qt/CI 미검증.

재현:
python3 -B -m unittest apps.native.tests.test_archive_create_names
python3 -B -m apps.native.tests.benchmark_archive_create_names
