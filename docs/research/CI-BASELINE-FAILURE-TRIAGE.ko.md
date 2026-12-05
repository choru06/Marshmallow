# 공개 기술 연구 46 — main/#17/#18 실제 CI 실패 분석 및 통합 gate

2026-12-04 · INT-R01–03 / COMPAT-T05
GitHub check-runs 및 실제 Actions job 로그를 connector로 읽었다. 기준 main 4c5c224, #17 연구 시작 head d5f2ed8, #18 최신 ab34848. 동일 이름 check의 실패 비교를 넘어서 실제 실패 테스트와 경고를 확인했다. CI를 재실행하거나 통합 PR을 병합하지 않았다.

## 동일 실패 signature 확인

| 검사 | main | #17 시작 head | #18 최신 head |
| --- | --- | --- | --- |
| check | [로그](https://github.com/choru06/Marshmallow/actions/runs/47299914853/job/144928589918) | [로그](https://github.com/choru06/Marshmallow/actions/runs/47302236750/job/144937227036) | [로그](https://github.com/choru06/Marshmallow/actions/runs/47302341222/job/144936744971) |
| qml-state | [로그](https://github.com/choru06/Marshmallow/actions/runs/47299914858/job/144928590205) | [로그](https://github.com/choru06/Marshmallow/actions/runs/47302247099/job/144936457026) | [로그](https://github.com/choru06/Marshmallow/actions/runs/47302341479/job/144936828440) |
| shell-components | [로그](https://github.com/choru06/Marshmallow/actions/runs/47299914853/job/144928590464) | [로그](https://github.com/choru06/Marshmallow/actions/runs/47302236750/job/144937226633) | [로그](https://github.com/choru06/Marshmallow/actions/runs/47302341222/job/144936744579) |

세 기준점 모두 check에서 동일 DND subtest 5개, qml-state에서 동일 2개, shell-components에서 동일 2개 binding-loop 경고로 실패. shell-components는 51 suite 중 50 passed/1 failed. settings suite 자체 QtTest는 27 passed/0 failed지만 warning gate가 실패했다. services/everyday-tools는 세 기준점에서 success. #18 [compatibility-contract](https://github.com/choru06/Marshmallow/actions/runs/47302341341/job/144936744833)는 실제 로그에 Ran 19 tests 및 success. 기존 실패로 가려진 후속 검사까지 통과했다고 판단하지 않는다.

## 1. DND — 테스트 mock과 실제 helper의 불일치

main [tests/test_security.py](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/tests/test_security.py)의 test_dnd_rejects_nonfinite_and_invalid_dates는 shutil.which를 mock하고 quiet()를 patch한다. 실제 [bridge.py dnd()](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/bridge.py#L352)는 output() 호출 및 읽기 실패 시 None을 반환한다. 실제 CI 5개 subcase 모두 None != {'enabled':False}. 테스트가 의도한 parser 경로가 아니라 read-failure 경로를 실행한다는 강한 정적 근거다. parser 자체의 모든 정상/비정상 처리를 검증한 결과가 아니다.

#10 [567037e tests/test_security.py](https://github.com/choru06/Marshmallow/blob/567037e095b72fcc7b02b910f249b34b6bd593eb/tests/test_security.py) 및 #12 [ba712de tests/test_security.py](https://github.com/choru06/Marshmallow/blob/ba712de22350071974a73f289797d1e51c1cd2c7/tests/test_security.py)는 output patch 및 failed-read unknown 테스트를 이미 추가. #10은 int 직접 parse 및 길이 최소 6, #12는 정확히 6개 및 숫자 정규식으로 더 엄격한 comma-date parse. 기존 KConfig/ISO 정상값과 read-failure unknown을 유지하면서 어느 계약을 합칠지 결정한다. 제3의 중복 수정 PR 대신 기존 후보 통합 테스트 권고.

## 2. DeviceState — missing과 explicit null, on-demand radio list

main qml-state 로그는 test_malformed_radio_lists_are_rejected_as_partial_or_full(wifiList=None)에서 True is not false, test_radio_lists_merge_and_survive_periodic_status에서 radio lists가 예상 snapshot에 없는 차이를 보고한다. 실제 [DeviceState.qml](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/DeviceState.qml#L63)은 full status에서 onDemandFields의 undefined를 omission으로 취급한다. [test_device_state.py](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/tests/test_device_state.py)는 실제 QML fixture를 통해 null rejection과 mutation reply merge/periodic retention을 기대한다.

#10 [DeviceState](https://github.com/choru06/Marshmallow/blob/567037e095b72fcc7b02b910f249b34b6bd593eb/companion-shell/DeviceState.qml)는 hasOwnProperty 및 known key 복사를, #12 [DeviceState](https://github.com/choru06/Marshmallow/blob/ba712de22350071974a73f289797d1e51c1cd2c7/companion-shell/DeviceState.qml)는 actual Object.keys 검증/unknown rejection을 추가했다. Qt QVariant conversion과 실제 mutation result까지 확인해야 하며 정적 비교만으로 두 failure 해결을 단정하지 않는다. schema ownership, explicit null/missing/empty list, unknown fields 및 generation 계약을 합친 후 실제 QML 16 tests를 실행한다.

## 3. 설정 바인딩 루프

세 로그 모두 tests/qml/tst_settings.qml의 Config editingOptions 및 AppearanceSettings options binding loop 경고, production source Config.qml:511, AppearanceSettings.qml:11. [Config](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/Config.qml#L511)의 editingOptions는 queuedOptions || pendingOptions || savedOptions(), [AppearanceSettings](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/AppearanceSettings.qml#L11)의 options는 theme.editingOptions. [fixture](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/tests/qml/tst_settings.qml)는 초기/빠른 수정/실패/undo/notify를 포함한다. 실제 dependency cycle 전체는 profiler/Qt 재현 필요. 경고 필터를 제거하거나 binding을 무작정 끊어 green을 만들지 않는다.

## 병합 gate

CI-T01: #10/#12의 DND parser+test를 한 통합 후보에 정리, read failure/invalid/valid 구분 및 전체 security step 재실행. CI-T02: DeviceState radio schema + Qt boundary, 16 tests와 screen actions/reconnect test. CI-T03: settings suite의 실제 binding dependency 재현 및 cycle 제거, 27 tests+warning-free, 기존 optimistic edits/Undo 유지. CI-T04: 공통 검사 전체 재실행, 새 #18 compatibility 19개 및 #15/#16/standalone 회귀 포함. latest head/merge candidate SHA를 기록한다.

이번은 실제 로그 및 정적 source 대조다. source를 고치거나 CI를 재실행하지 않았다. #17의 이후 head에 대한 최종 CI 상태는 이 문서의 비교 범위가 아니다.
