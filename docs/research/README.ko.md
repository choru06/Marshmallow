# 공개 기술 후속 연구 — 2026-12-04

[기술 흡수·독립 데스크톱 확장 전략](../OS-TECHNOLOGY-STRATEGY.ko.md) · [첫 기술 연구 리포트](../OS-TECHNOLOGY-RESEARCH-20261204.ko.md)

REA나 폐쇄 바이너리 없이 공개 소스, 공식 API, 명세 및 마시멜로의 실제 소스에서 조사한 결과다. 문서마다 출처, 현재 코드와의 중복 여부, 적용 계약, 구현 티켓, 재현 계산 및 검증 범위를 구분했다. 원본 OS 코드/자산을 복사하지 않는다.

| 연구 | 실행한 검증 | 후속 작업 |
| --- | --- | --- |
| [01 검색·파일·3D 에셋](SEARCH-ASSET-INDEX.ko.md) | SQLite 3.46.1 FTS5 14개 질의·tokenizer 조합 | SR-01–06: LauncherLogic 보존, Baloo/opt-in 인덱스, 썸네일 worker |
| [02 Wayland 창·독립 세션](WAYLAND-WORKSPACE-STATE.ko.md) | 합성 Niri 이벤트 7개 시나리오 | WIN-E01–06: #14 event reducer, workspace, portal·lock |
| [03 모션·렌더 정밀도](RENDER-MOTION-PRECISION.ko.md) | 4개 주사율 spring 계산, retarget, 분수 배율 12조합 | MOT-P01–03 / MAT-P01–03: #11·#12 비교, 실제 presentation/HDR |
| [04 MallowKit·재질·테마](MALLOWKIT-THEME-CONTRACT.ko.md) | 기존 팔레트 8개 × 역할 3 × 표면 3 × 배경 2 × opacity 3 = 432개 대비 계산 | KIT-C01–04 / EXT-C01–02: 공용 theme snapshot, #13 HCT, 안전한 theme package |
| [05 배포·복구·공급망](RELEASE-RECOVERY-SUPPLY-CHAIN.ko.md) | 두 합성 ZIP 재현성 모델 A/B | REL-01–06: 실제 release hash, 버전 이전, 복구 및 서명 검증 |
| [06 시스템 서비스](SYSTEM-SERVICE-EVENT-CONTRACTS.ko.md) | owner/revision 3개, 미디어 진행률 3개 합성 사례 | SYS-01–07: Rust 서비스/DeviceState, 장치·전원·알림·MPRIS |

## 착수 순서

1. **통합 선행:** 기존 #10, #11, #12, #13, #14의 겹치는 계약/테스트를 합쳐 실제 통합 후보 기준점을 확정한다. 별개로 진행 중인 #15/#16의 AI·MallowKit은 각 PR 승인 및 권한 계약 이후 연결한다.
2. **낮은 위험의 증분 적용:** existing LauncherLogic의 테스트를 유지한 검색 provider, ThemeSnapshot/대비 보호, event-driven device state, 진단 기록. 미지원/권한 철회 시 기존 동작으로 돌아간다.
3. **실기기 의존 과제:** 주력 컴포지터 선정, 실제 Wayland frame/입력/IME·HDR·GPU 측정, workspace restore, portal/lock, device·sleep/resume, package 배포.
4. **장기 연구:** 자체 OS 이미지, 전체 앱 생태계·AI 작업 격리, 코드 실행 확장. 실제 사용자 승인 및 보안·라이선스 평가 후 진행.

문서 안의 독립 계산/합성 모델은 실제 제품 구현·프레임 측정·보안 테스트 통과를 의미하지 않는다. 새 생산 구현은 관련 연구 ID를 PR에 적고, 기준 head, 실제 diff, upstream 출처/라이선스, 기존 회귀, 실패 복구, 환경/측정 결과를 첨부한다. 폐쇄형 OS의 내부 동작은 공개적으로 확인된 수준만 명시하며 REA 실행이나 상용 바이너리 분석은 수행하지 않았다.
