# 공개 기술 연구 13 — 최신 PR 통합 위험 재조사

2026-12-04 · P0 / INT-01 · [최초 교집합 조사](../archive/OS-TECHNOLOGY-RESEARCH-20261204.ko.md)
조사 시작 시 PR #17은 18 commits, main은 4c5c224. 아래는 GitHub REST pull files 페이지의 실제 경로 및 줄 수를 재수집한 결과다. Git merge, CI 실행, 전체 코드 감사는 하지 않았다.

| PR | 고정 head | 파일 | 추가/삭제 |
| --- | --- | ---: | ---: |
| #9 | [103b730](https://github.com/choru06/Marshmallow/tree/103b730beb438ee4c256a0ea9532e43de7c3959a) | 18 | 2467/53 |
| #10 | [567037e](https://github.com/choru06/Marshmallow/tree/567037e095b72fcc7b02b910f249b34b6bd593eb) | 59 | 1477/173 |
| #11 | [3092f42](https://github.com/choru06/Marshmallow/tree/3092f42ad64a901a3a7dc831f46c6699dfd0eaf8) | 63 | 9435/352 |
| #12 | [ba712de](https://github.com/choru06/Marshmallow/tree/ba712de22350071974a73f289797d1e51c1cd2c7) | 25 | 658/136 |
| #13 | [362ae7a](https://github.com/choru06/Marshmallow/tree/362ae7a5dae93243fa7f9dc48c3377229df314dd) | 48 | 3528/66 |
| #14 | [aca2769](https://github.com/choru06/Marshmallow/tree/aca2769b50e8850c865e298449b9c364995114b8) | 16 | 504/57 |
| #15 | [993416b](https://github.com/choru06/Marshmallow/tree/993416b4642ca16c6ae827747732ae073a3196ce) | 19 | 2243/0 |
| #16 | [cc714d4](https://github.com/choru06/Marshmallow/tree/cc714d48fba7597ed64ef7d90277acd60367c8e6) | 30 | 2630/0 |

#14의 base는 refactor/standalone이며 나머지는 main. #13/#15/#16은 draft. #17은 이 문서의 분석 대상에서 제외한다.

## 실제 변경 경로 교집합

| PR | #9 | #10 | #11 | #12 | #13 | #14 | #15 | #16 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| #9 | — | 12 | 11 | 3 | 12 | 2 | 0 | 0 |
| #10 | 12 | — | 17 | 12 | 16 | 2 | 0 | 0 |
| #11 | 11 | 17 | — | 6 | 15 | 3 | 0 | 0 |
| #12 | 3 | 12 | 6 | — | 5 | 0 | 0 | 0 |
| #13 | 12 | 16 | 15 | 5 | — | 2 | 0 | 0 |
| #14 | 2 | 2 | 3 | 0 | 2 | — | 0 | 0 |
| #15 | 0 | 0 | 0 | 0 | 0 | 0 | — | 0 |
| #16 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — |

최초 조사 대비 #10↔#13: 14→16, #11↔#13: 13→15, #9↔#10: 10→12, #9↔#11: 9→11, #9↔#13: 10→12. #14도 AppearanceSettings.qml/Config.qml 변경으로 새로운 교집합이 생겼다. 서로 다른 base의 경로 교집합은 직접 merge 충돌 수가 아니다.

| 공통 경로 | 해당 PR | 계약 |
| --- | --- | --- |
| AppearanceSettings.qml / Config.qml | 9,10,11,13,14 | 기존 schema·기본값·migration·binding 및 사용자 데이터 보존 |
| bridge.py / tests/test_screen_actions.py / tests/test_security.py | 9,10,11,12,13 | 실행 허용 목록·입력 검증·오류/timeout·window/출력 식별자 |
| ScreenShell.qml / Launcher.qml / doctor.py / start.sh / check.yml | 9,10,11,13 | 공통 시작 및 설치, 상태/검사, 테스트 환경·필수 검사를 제거하지 않음 |
| DeviceState.qml / tests/test_device_state.py | 10,11,12,13 | 단일 상태 소유자, freshness/unknown, mutation generation |
| Controls.qml / shell.qml | 9,10,13 | 설정/권한 요청 및 UI lifecycle |
| SurfaceShadow.qml | 10,11,12 | 캐시·DPR·shader fallback·geometry 단일 계약 |

## 통합 작업의 정의

- INT-R01: 각 PR의 목표/변경 함수/테스트 계약을 동일 표로 표시. 기존 설정과 장치 상태, IPC, render fallback 우선.
- INT-R02: main 고정 SHA 위 임시 통합 후보를 생성해 #10 안정화, #11/#12의 공통 렌더 영역, #13/#9의 설정·런처 연결을 작은 단위로 비교한다. 실제 merge/cherry-pick 후 conflict를 분류한다. #14는 standalone 안에서 별도 검증하고 두 경로의 설정 계약을 맞춘다. 이 순서는 제안이며 PR 승인/병합 명령이 아니다.
- INT-R03: 기존 CI, 테스트 수, 경고 검사, 지원되지 않는 환경 처리, 신규 shader pack, smoke, install/remove/update/recover 및 원본 파일 보존을 동일 통합 head에서 재검증.
- INT-R04: #15/#16은 경로 중복이 없지만 app/host transport, revision, 승인 및 IME 취소의 의미 계약이 의존한다. 계산기 preview fixture부터 실제 연결한다.
- INT-R05: #11 최신 로드맵에서 확인한 기존 motion_report.py, 실제 Qt 콜백 간격 수집 및 4종 qsb 픽셀 검증 경로를 재사용한다. 최신 CI 결과와 실제 물리 GPU 측정은 별개.

## 재현 및 한계

GitHub API에서 각 pull의 /files?per_page=100&page=N을 끝까지 조회하고 filename의 집합 교집합 및 additions/deletions 합산을 계산했다. 최초 보고서의 재현 스크립트 참조. 이번 수치는 조사 시작 당시 head이며 이후 변경 시 다시 조회한다. 변경 경로 중복은 우선 검토 목록이지 실제 줄 단위 충돌, 결함, CI 실패를 의미하지 않는다. 실행 코드/다른 PR은 수정하지 않았다.
