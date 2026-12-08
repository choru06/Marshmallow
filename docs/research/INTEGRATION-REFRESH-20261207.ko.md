# 공개 기술 연구 53 — 12월 7일 통합 기준점 재설정

2026-12-07 · INT-R01–05. [이전 PR 통합 연구](INTEGRATION-REFRESH-20261204.ko.md) 및 [CI 연구 46](CI-BASELINE-FAILURE-TRIAGE.ko.md)의 후속. #17은 병합 완료(68 commits, 51 files, 4241 additions, 조회 head db3528a18a323c3c4c7d203ae92308ad5dd72bdb). 새 연구는 main 366e7d930b05105d008fa31129c0ab59a4ca1d28에서 분기했다. 연구 시점의 저장소 tree 1685 entries, recursive 조회 truncated=false. 이전 #9~#18 중심 연구는 당시 기준이며 현재 구현의 전체 상태가 아니다.

## 현재 열린 PR 구조

두 번째 open list 조회에서 총 45개, main 직접 대상 25개, 다른 branch 대상 20개. 첫 조회와 수가 달라질 만큼 개발이 활발하므로 전체 open count는 순간값. 모든 PR의 소스 및 CI를 검토했다는 뜻은 아니다. 관심 후보 9개의 head/base 및 /files 응답을 실제 조회했다.

| PR | head | base | 변경 경로 수 |
| --- | --- | --- | ---: |
| [#401](https://github.com/choru06/Marshmallow/pull/401) | 3b7f888 | main | 12 |
| [#424](https://github.com/choru06/Marshmallow/pull/424) | b62475d | feat/compositor-vkms-live-scene-scanout | 8 |
| [#432](https://github.com/choru06/Marshmallow/pull/432) | 618a379 | feat/compositor-vkms-event-driven-presentation | 8 |
| [#430](https://github.com/choru06/Marshmallow/pull/430) | 18ec493 | feat/workspace-dynamic-tiling | 6 |
| [#438](https://github.com/choru06/Marshmallow/pull/438) | e9184d5 | main | 8 |
| [#439](https://github.com/choru06/Marshmallow/pull/439) | e8a425d | main | 7 |
| [#440](https://github.com/choru06/Marshmallow/pull/440) | 99bc1df | main | 4 |
| [#441](https://github.com/choru06/Marshmallow/pull/441) | b2332e4 | main | 2 |
| [#442](https://github.com/choru06/Marshmallow/pull/442) | 32f82f3 | main | 9 |

## 실제 변경 경로 교집합 (merge conflict 수가 아님)

| 쌍 | 경로 중복 | 핵심 |
| --- | ---: | --- |
| 401 / 424 | 6 | backend/headless, backend/mod, lock, render, state, headless test |
| 401 / 432 | 5 | backend/headless, backend/mod, backend/winit, main, headless test |
| 424 / 432 | 4 | VKMS-TEST, backend/headless, backend/mod, headless test |
| 401 / 430, 424 / 430, 432 / 430 | 각각 1 | compositor/tests/headless.rs |
| 438 / 440 | 3 | FavoriteFoldersCard.qml, favorite_folders.py, MODERN-OS-FOUNDATION |
| 439 / 442 | 6 | apps/native/files.py, files_host.py, qml/Files.qml, tests/test_qml.py, native README, NATIVE-APPS |

다른 base에 대한 /files diff의 교집합이며 stacked PR의 선행 변경 전체를 포함하지 않는다. #441은 위 8개와 해당 조회 경로 교집합이 없으나 favorite data contract는 공유한다. #401의 원래 6개 PR을 별도 병합하고 다시 같은 통합 변경을 중복 적용하지 않는다. #424→#432는 선행 branch와 함께 최신 main 재기준/CI를 확인한다. #430은 #399→#408→#414→#417→#428→#430의 본문 의존성을 확인했으므로 개별 PR의 green을 전체 통합 성공으로 판단하지 않는다.

## CI 실제 조회

| 기준 | 확인한 증거 |
| --- | --- |
| #401 | build-test, msrv, check 성공; qml-state, shell-components 실패 |
| #424 | build-test, msrv 성공; 공통 검사 다수 취소 |
| #432 | build-test, msrv 성공; 공통 검사 취소/대기 |
| #430 | build-test, msrv 성공; 공통 검사 취소/대기 |
| #441 | qml-state 성공; everyday-tools 실패; native-apps 대기 |
| #442 | native-apps 대기, shell-components 진행 중 |
| main 366e7d9 | protocol 성공, 확인 시점 다른 공통 검사 대기 |

위 결과는 각 head의 check-runs 조회 시점으로 다른 run의 재실행 상태 및 현재 merge candidate를 보장하지 않는다. 대표 로그 링크:
[#401 compositor build-test](https://github.com/choru06/Marshmallow/actions/runs/47675467136/job/146164120319), [#424](https://github.com/choru06/Marshmallow/actions/runs/47714122580/job/146286304334), [#432](https://github.com/choru06/Marshmallow/actions/runs/47714665542/job/146288019829), [#430](https://github.com/choru06/Marshmallow/actions/runs/47714427971/job/146287282840), [#441 everyday-tools](https://github.com/choru06/Marshmallow/actions/runs/47718669132/job/146300879478). 이번에는 check summary를 확인했으며 최신 실패 로그의 구체 원인은 다시 분석하지 않았다. 이전 DND/DeviceState/QML failure signature가 현재 main에서도 동일하다고 추정하지 않는다.

## 새 연구 우선순위

1. P0 통합 compositor: #401 및 VKMS/GLES/tiling stack의 최신 통합 후보에서 기존 잠금/입력/presentation/recording 불변식을 검증. 실제 DRM·libseat·libinput·hotplug은 별도 단계. [연구 50](EGL-READBACK-BASELINE-20261207.ko.md), [연구 51](VKMS-PRESENTATION-STATE-RESEARCH.ko.md).
2. P0 파일/제작 환경: #438/#440 검색·미리보기와 #439/#442 native list/정렬/실행을 각각 일관된 UI generation과 worker contract로 통합. #441의 중복 JSON 거부 및 directory fsync 이후에도 오류/실제 상태 구분. [연구 52](FILE-OPEN-DESCRIPTOR-HANDOFF.ko.md).
3. P1 실제 renderer 성능: 기존 #432 software EGL CI와 독립 llvmpipe 결과를 기준으로 실제 timing 분리, capture/recording의 공유 자원 및 frame pacing. GPU/zero-copy 및 물리 HDR은 증거 필요.
4. P1 사용자 경험: 최신 MallowKit·파일 관리자·메모·작업 관리자 및 자체 compositor의 실제 Qt/Wayland/IME/accessibility/터치 테스트. 초기 #17의 기능 제안이 현재 구현된 경우 새 기능 제안보다 실제 회귀를 우선.
5. P1 AI/Compat: 최신 main의 typed app capability, 승인, 파일 identity, 실제 앱 카탈로그와 자원 진단의 구현 상태를 재대조. 이전 연구의 미검증을 자동으로 완료 처리하지 않는다.

컴포지터는 현재 [COMPOSITOR.ko.md](../COMPOSITOR.ko.md)에서 GPL-3.0-or-later 영역, 나머지 셸·앱 MIT 영역과 IPC 경계를 명시한다. 초기 전략의 MIT 설명만으로 compositor 코드를 복제하거나 MIT 쪽으로 이전하지 않는다. 새 문서는 독립 연구이며 생산 코드·기존 PR·main 및 workflow를 수정하지 않았다.