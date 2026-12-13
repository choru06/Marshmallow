# 전용 컴포지터 및 작업 공간 세부 문서 (`docs/compositor/`)

[상위 문서 목차](../README.ko.md) · [전용 컴포지터 종합 규격 (COMPOSITOR.ko.md)](../COMPOSITOR.ko.md) · [VKMS DRM 검증](../../compositor/VKMS-TEST.ko.md) · [QEMU 2화면 검증](../../compositor/NATIVE-TWO-SCREENS-VM.ko.md) · [출처 기록](../../compositor/PROVENANCE.md)

`marshmallow-compositor`의 후보 평가, 보조 기술·입력 브리지, 그리고 컴포지터 그룹 제어 프로토콜과 연동되는 셸 작업 공간 도구 규격입니다.

| 문서 | 다루는 내용 |
| --- | --- |
| [COMPOSITOR-EVALUATION.ko.md](COMPOSITOR-EVALUATION.ko.md) | 외부 Wayland 컴포지터 후보 비교 평가 및 자체 Smithay 컴포지터 선택 근거 |
| [COMPOSITOR-SCREEN-READER.ko.md](COMPOSITOR-SCREEN-READER.ko.md) | 화면 낭독기(Orca) `KeyboardMonitor` D-Bus 연동 및 키 가로채기 보안 규격 |
| [COMPOSITOR-TEXT-INPUT-V1.ko.md](COMPOSITOR-TEXT-INPUT-V1.ko.md) | Chromium·Electron 한글 입력을 위한 `zwp_text_input_v1` 브리지 규격 |
| [SNAP-GROUP-PROFILES.ko.md](SNAP-GROUP-PROFILES.ko.md) | 스냅 그룹 세션 복원과 작업 환경 프로필(`ToolsPanel` `profiles` 탭 연동) |
| [WORKSPACE-OVERVIEW.ko.md](WORKSPACE-OVERVIEW.ko.md) | 작업 공간 Overview 및 창 찾기(`ToolsPanel` `overview`·`window-search` 탭 연동) |
| [DESKTOP-SEARCH.ko.md](DESKTOP-SEARCH.ko.md) | 데스크톱 통합 탐색 및 명령 팔레트(`ToolsPanel` `navigator`·`palette` 탭 연동) |
