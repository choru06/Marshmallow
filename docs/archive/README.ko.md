# 과거 리뷰 · 인수인계 · PR 기록 아카이브 (`docs/archive/`)

[상위 문서 목차](../README.ko.md) · [공개 기술 연구 목차](../research/README.ko.md) · [검증 기록 (VERIFICATION.md)](../../VERIFICATION.md)

특정 시점의 코드 리뷰, 웨이브 인수인계, 초기 PR 충돌 해결 기록과 병렬 PR 작업에서 작성된 초단문 설계·검증 메모 335건의 도메인별 통합본을 보관하는 아카이브입니다. 현행 기능 사용법과 설계 규격은 [상위 문서 목차](../README.ko.md)를 기준으로 확인하세요.

## 1. 병렬 PR 설계·검증 메모 도메인별 통합본 (335건 통합)

`docs/research/`에 개별 초단문 파일로 분산되어 있던 PR별 구현·벤치마크·회귀 검증 메모를 내용 손실 없이 7개 도메인 문서로 통합했습니다.

| 통합 문서 | 수록 건수 | 다루는 영역 |
| --- | ---: | --- |
| [PR-NOTES-SUGAR-CRAFT.ko.md](PR-NOTES-SUGAR-CRAFT.ko.md) | 96건 | 디저트 표면·광학·촉감·마이크로인터랙션 (`SUGAR-*`, `CREAM-*`, `FOAM-*` 등) |
| [PR-NOTES-SHELL-CONTROLS.ko.md](PR-NOTES-SHELL-CONTROLS.ko.md) | 96건 | 제어 센터, 입력·초점·접근성, 테마·모션 설정, 위젯, 다이나믹 아일랜드, 알림·토스트 |
| [PR-NOTES-NATIVE-APPS.ko.md](PR-NOTES-NATIVE-APPS.ko.md) | 60건 | `apps/native/` 기본 앱(파일·메모·음악·동영상·사진·PDF·압축·리더·글꼴·디스크·계산기 등) 및 `MallowKit` |
| [PR-NOTES-STANDALONE-SERVICES.ko.md](PR-NOTES-STANDALONE-SERVICES.ko.md) | 34건 | 독립 세션 Rust 데몬, D-Bus 브리지, 잠금·절전, 오디오·Wi-Fi·블루투스·캡처·녹화·원격 |
| [PR-NOTES-SHELL-SEARCH-WINDOWS.ko.md](PR-NOTES-SHELL-SEARCH-WINDOWS.ko.md) | 25건 | 앱 보관함, 통합 검색, 빠른 도구, 창 제어·작업 공간 탐색 |
| [PR-NOTES-COMPOSITOR-WAYLAND.ko.md](PR-NOTES-COMPOSITOR-WAYLAND.ko.md) | 19건 | 전용 컴포지터(`compositor/`), 뷰포트·Overview, 버퍼·커서·DRM/DPMS/감마 |
| [PR-NOTES-COMPAT-AI-CI.ko.md](PR-NOTES-COMPAT-AI-CI.ko.md) | 5건 | 호환 계층, 앱 실험실, AI, CI 대기열 및 웨이브 통합 점검 |

## 2. 시점별 인수인계 · 코드 리뷰 · 통합 스냅샷

| 문서 | 기준 시점 | 내용 요약 |
| --- | --- | --- |
| [HANDOFF-2026-12-06.ko.md](HANDOFF-2026-12-06.ko.md) | `2026-12-06` (`df8ca143`) | 초기 작업 트리 69개·PR #1~#297 복구 및 병합 인수인계 기록 |
| [DESKTOP-WAVE2A-HANDOFF.ko.md](DESKTOP-WAVE2A-HANDOFF.ko.md) | `2026-12-09` | Wave 2A 데스크톱 탐색·명령 팔레트 `ToolsPanel` 통합 인계 기록 (병합 완료) |
| [FILE-PR-SYNTHESIS.ko.md](FILE-PR-SYNTHESIS.ko.md) | `2026-12-09` | Files 이전 PR 9개 스택 합성 결정 및 독립 네이티브 앱 통합 차이 검토 |
| [COMPOSITOR-DESKTOP-QUALITY.ko.md](COMPOSITOR-DESKTOP-QUALITY.ko.md) | `2026-12-09` | 전용 컴포지터 창 가족·팝업·터치·유휴 처리 개선 PR 기록 |
| [COMPOSITOR-INTERACTION-QUALITY.ko.md](COMPOSITOR-INTERACTION-QUALITY.ko.md) | `2026-12-09` | 전용 컴포지터 입력·상태 품질 개선 PR 기록 |
| [COMPOSITOR-RUNTIME-QUALITY.ko.md](COMPOSITOR-RUNTIME-QUALITY.ko.md) | `2026-12-09` | 전용 컴포지터 실행 품질·호환성 개선 PR 기록 |
| [COMPOSITOR-OVERVIEW-TOUCH.ko.md](COMPOSITOR-OVERVIEW-TOUCH.ko.md) | `2026-12-09` | Overview 카드 터치 버튼 48px 개선 PR 메모 |
| [COMPOSITOR-PLACEMENT-BOUNDARY.ko.md](COMPOSITOR-PLACEMENT-BOUNDARY.ko.md) | `2026-12-09` | 창 배치 중복 방지 및 점수 계산 가지치기 PR 메모 |
| [SWITCHER-IDENTITY-PERFORMANCE.ko.md](SWITCHER-IDENTITY-PERFORMANCE.ko.md) | `2026-12-09` | 독립 셸 창 전환기 MRU 인덱싱 성능 메모 |
| [MOTION-ROADMAP.ko.md](MOTION-ROADMAP.ko.md) | `2026-12-04~06` | PR #11 기반 초기 모션 백로그 및 커밋별 진행 로그 |
| [OS-TECHNOLOGY-RESEARCH-20261204.ko.md](OS-TECHNOLOGY-RESEARCH-20261204.ko.md) | `2026-12-04` | 열린 PR #9~#16 교집합 및 셰이더·Wayland·AI 초기 연구 리포트 |
| [REPORT-FOLLOWUP.ko.md](REPORT-FOLLOWUP.ko.md) | `2026-12-04` | 초기 기술 리포트 후속(Wayland 배경 블러·재질·Fcitx5) 메모 |
| [CODE-REVIEW-2026-12-03.ko.md](CODE-REVIEW-2026-12-03.ko.md) | `2026-12-03` | 설정 덮어쓰기·알림 소유권·SVG 파서 등 실패 경로 코드 리뷰 |
| [INTEGRATION-REVIEW.ko.md](INTEGRATION-REVIEW.ko.md) | `2026-12-02` | 초기 PR #1~#5 통합 충돌 해결 및 검증 기록 |
| [IMPROVEMENTS.ko.md](IMPROVEMENTS.ko.md) | `2026-12-02` | 초기 강조 대비·48px·IME·캡처 개선 검증 기록 |
| [APP-LAB-REVIEW.ko.md](APP-LAB-REVIEW.ko.md) | `2026-12-02` | 앱 실험실 초기 코드 리뷰 및 안정성 보강 기록 |
| [UNSLOP-REVIEW.ko.md](UNSLOP-REVIEW.ko.md) | `2026-12-02` | 마시멜로 0.1 초기 화면 밀도·조판 검수 메모 |
| [DESKTOP-EXPERIENCE.ko.md](DESKTOP-EXPERIENCE.ko.md) | 초기 0단계 | 초기 데스크톱 경험 요약 및 자유 창 정렬(`Super+Ctrl+C`) 검증 메모 |
