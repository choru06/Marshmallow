# 휴지통 일괄 선택 상한에서 조기 종료
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 FilesHost는 selectAllTrashFiles에서 모든 visible row의 정책을 검사하고 dict를 만든 뒤 100개 제한을 적용했다. shared candidate iterator, 현재 selection.allowed의 file domain, 101번째 고유 후보에서 실패 확정 및 기존 선택 유지. 정확히 100 이하 및 비지원 파일, 중복 row, 승인 시 재검증은 기존 계약 보존. 전체 선택의 일부만 선택하지 않는다.

로컬 CPython 3.13.5 추출 함수/CopySelection.select_all_files 동등 구현 4/4 테스트, 250 deterministic randomized mixed cases. 5000개 all eligible에서 policy 5000→101회. Path.is_relative_to 기반 호스트 정책 모사, 31쌍 AB/BA p50/p95 ms: all 293.814/358.576→6.398/7.858, sparse(49 eligible) 4.617/8.157→4.988/8.439. sparse는 전체 순회 및 file-domain set 비용이 남는다. 실제 Qt/UI 지연이 아닌 합성 분류 경로. CI test_files*.py discovery, 실제 전체 repo/Qt 미검증.

재현: python3 -B -m unittest apps.native.tests.test_files_trash_selection_cost; python3 -B -m apps.native.tests.benchmark_files_trash_selection
