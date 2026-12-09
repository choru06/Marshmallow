# 최근 파일 권한 관측의 게시 경계
기준 main 8c1df618aee53ad01af8330087ff28e29db6db86. read_bookmarks는 XML 파싱 직후 provider inode를 재검사하지만, 그 후 목록 순위 계산·대상 lstat/access 중 기록 변경/삭제/비공개 전환이 가능했다. 새 공통 snapshot은 실제로 읽고 검증한 provider signature를 전달하고, 목록/검색은 bounded 결과 수집 직후, 선택 동작은 실제 선택 행이 생성된 직후 한 번 더 확인한다. 마지막 검사는 외부 provider 변경과 IPC dispatch를 원자적으로 묶는 락은 아니다. #1298은 긴 미리보기 렌더 이후 검사를 별도로 추가하고 있으며, 이 PR은 그 이전의 공통 관측 및 목록/검색/속성/선택 경계를 보완한다.

로컬 Linux의 main/candidate 동일 함수 추출본에서 실제 임시 XBEL/파일로 3 tests 실행. rewrite/atomic replace/remove × 7 동작=21개 baseline 실패, candidate 3 tests 전체 통과. 1000개 파일/21쌍 warm 파일시스템 A/B: 목록 10.356→10.215 ms, 20번째 선택 10.325→10.272 ms, 검색 11.189→11.289 ms(중앙값, 차이는 측정 변동 범위로 성능 개선 주장 없음). Path.lstat 호출은 provider 1→2, 대상 20→20으로 제한. 기존 파일/검색 결과 동등성 확인. 파일 매니저 호출 자체는 mock으로 검사했다.

```sh
python3 -B tests/test_recent_files.py
git show 8c1df618aee53ad01af8330087ff28e29db6db86:companion-shell/recent_files.py > /tmp/mm-recent-baseline.py
python3 -B tests/benchmark_recent_publication.py --baseline /tmp/mm-recent-baseline.py --candidate companion-shell/recent_files.py
```
## Wave 4B 통합 검증 (2026-12-09)

HEAD #1298의 미리보기 렌더 전후 provider 재검사를 보존하면서 #1366의 공통 snapshot·목록·검색·속성·선택 직전 세대 검사를 합쳤다. Qt 6.12.1 환경의 Pillow와 임시 Poppler 실행 파일·공유 라이브러리를 사용한 전체 최근 파일 검사는 57개 통과, 0개 실패, 0개 skipped였다. 시스템 패키지 설치 권한 없이 apt 패키지를 임시 경로에 추출해 검사했으며 실행 후 삭제했다. 기본 시스템 python3 실행은 이미지/PDF 의존성 부재로 8개 skipped, 기존 Qt 가상환경만 사용하면 Poppler 부재로 1개 skipped였다. Python 3.9 문법 검사도 통과했다.

동일 파일 1,000개, HEAD 56349e92와 통합 후보 21쌍 warm A/B의 p50: 목록 7.371→7.580 ms, 20번째 선택 7.781→7.799 ms, 검색 8.131→8.160 ms. 결과 동등성과 대상 lstat 20회 유지를 확인했고 provider lstat만 1→2회로 증가했다. 보안을 위한 게시 경계 검사이며 성능 향상은 주장하지 않는다. 파일 매니저 IPC는 mock 검증이며 실제 Wayland/파일 매니저와 외부 provider 변경의 원자성은 미검증이다.


통합 범위 밖 인계: 전체 Node 검사는 1,006개 통과·12개 실패였다. 실패 파일은 `tests/test_app_lab_transport.js`(8), `tests/test_audio_device_state.js`(1), `tests/test_pairing_recovery.js`(1), `tests/test_profile_launch_queue.js`(2)이며 본 작업에서 수정하지 않았다. AppLab fixture의 deadline 본문 탐색, audio fixture의 selectionGate 누락, pairing fixture의 함수 추출 실패를 별도 소유자가 확인해야 한다. 새 JS 검사는 기존 `.github/workflows/check.yml`의 `tests/test_*.js` glob에 포함되어 CI coverage 2개 검사 모두 통과했다. 추가 Python 경로·네이티브 녹화·화면 액션·독립 모니터·설치·세션 도구 8개 파일은 총 154개 통과했다.


Qt 6.12.1 통합 범위 검사는 controls 138 + focus_scroll 29 + idle_inhibit_lifecycle 9 + island 49 + recording_state 20 = 245개 통과, 실패·경고 0개였다. 소유 QML 14개 파일의 qmlformat 문법 파싱도 통과했다. 전체 QML 검사는 99개 suite 중 96개 통과·3개 실패였으며, QtTest 집계는 2,224개 통과·2개 실패였다. 실패 suite는 `components`(animationsEnabled 없는 fixture), `settings`(Config/PressSurface 바인딩 루프 경고), `tool_controls`(선택 팝업 포커스)로 모두 소유 범위 밖이다. Virtual Keyboard 미설치로 `ime_composition`은 runner에서 건너뛰었으며 통과 증거에 포함하지 않는다. 따라서 전체 저장소 GREEN이나 전체 QML 경고 0건을 주장하지 않는다.


`components`·`settings`·`tool_controls` 3개 suite를 별도로 재실행해도 같은 실패/경고가 모두 재현됐다(86개 통과, 2개 테스트 실패, 경고로 실패한 suite 1개). 해당 파일들은 소유 범위 밖이므로 수정하지 않았다.

### 통합 파일 목록

아래 35개 파일만 이 worker의 저장소 수정 범위다. HEAD에 이미 있는 `tests/test_input_check_coverage.js`는 수정 없이 함께 실행했다.

- 수정한 셸 소스(13): `companion-shell/BridgeProcess.qml`, `companion-shell/DisplayIdentifyState.qml`, `companion-shell/FocusGeometry.js`, `companion-shell/InputCheckCard.qml`, `companion-shell/InputCheckLogic.js`, `companion-shell/Island.qml`, `companion-shell/RecordingState.qml`, `companion-shell/ScreenShell.qml`, `companion-shell/Windows.qml`, `companion-shell/recent_files.py`, `companion-shell/shell.qml`, `companion-shell/standalone/IdleInhibitState.qml`, `companion-shell/standalone/StandaloneLogic.js`.
- 수정한 Rust 파일(3): `companion-shell/standalone/rust/Cargo.lock`, `companion-shell/standalone/rust/Cargo.toml`, `companion-shell/standalone/rust/src/main.rs`.
- 수정한 회귀 검사(9): `tests/qml/tst_controls.qml`, `tests/qml/tst_focus_scroll.qml`, `tests/qml/tst_island.qml`, `tests/qml/tst_recording_state.qml`, `tests/test_bridge_process.py`, `tests/test_focus_geometry.js`, `tests/test_input_check.js`, `tests/test_recent_files.py`, `tests/test_standalone_logic.js`.
- 새 Rust 모듈(1): `companion-shell/standalone/rust/src/record_output.rs`.
- 새 문서(2): `docs/research/DAEMON-BOUNDED-RECORD-OUTPUT.ko.md`, `docs/research/RECENT-PROVIDER-PUBLICATION.ko.md`.
- 새 회귀 검사·벤치마크(7): `tests/benchmark_recent_publication.py`, `tests/qml/tst_idle_inhibit_lifecycle.qml`, `tests/test_bridge_terminal_ownership.js`, `tests/test_display_identify_identity.js`, `tests/test_idle_inhibit_lifecycle.js`, `tests/test_recording_start_lifecycle.js`, `tests/test_workspace_presentation.js`.
