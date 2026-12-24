# Marshmallow 문서 목차

[저장소 소개 (README.md)](../README.md) · [기여 및 테스트 안내 (CONTRIBUTING.md)](../CONTRIBUTING.md) · [작업 지침 (AGENTS.md)](../AGENTS.md) · [검증 기록 (VERIFICATION.md)](../VERIFICATION.md) · [제삼자 라이선스 (THIRD_PARTY.md)](../THIRD_PARTY.md)

Marshmallow(마시멜로)의 설계 규격, 사용자·설치 안내, 도메인별 세부 문서와 과거 통합 기록을 주제별로 정리한 전체 문서 색인입니다.

---

## 1. 제품 방향 · 전략 · 로드맵

| 문서 | 다루는 내용 |
| --- | --- |
| [PRODUCT-DIRECTION.ko.md](PRODUCT-DIRECTION.ko.md) | 디저트 데스크톱의 제품 원칙, 대상 사용자, 출시 전 확인 과제 |
| [ROADMAP.ko.md](ROADMAP.ko.md) | v0.1~v1.0 마일스톤 백로그 및 완료 조건 |
| [MODERN-OS-FOUNDATION.ko.md](MODERN-OS-FOUNDATION.ko.md) | 독립 데스크톱 필수 기능(OS-01~60) 확장 기획 및 복구·작업 관리자 설계 |
| [NATIVE-SESSION-ESSENTIALS.ko.md](NATIVE-SESSION-ESSENTIALS.ko.md) | 전용 컴포지터·독립 세션 76개 필수 기능 및 출시 전 점검표 |
| [OS-TECHNOLOGY-STRATEGY.ko.md](OS-TECHNOLOGY-STRATEGY.ko.md) | 공개 소스 기반 기술 흡수 및 독립 데스크톱 확장 전략 |

## 2. 독립 Wayland 세션 · 설치 · 복구 (현재 주력 기준)

| 문서 | 다루는 내용 |
| --- | --- |
| [STANDALONE.ko.md](STANDALONE.ko.md) | Rust 데몬(`marshmallow-daemon`) + Quickshell 독립 Wayland 세션 구조·창 제어·시스템 서비스 |
| [STANDALONE-PROTOCOLS.ko.md](STANDALONE-PROTOCOLS.ko.md) | 표준 Wayland 창 목록 프로토콜 및 데몬 IPC 안정성 계약 |
| [SESSION-PROFILES.ko.md](SESSION-PROFILES.ko.md) | 독립 로그인 세션 실험 프로필 및 외부 컴포지터 연동 |
| [SESSION-COMFORT.ko.md](SESSION-COMFORT.ko.md) | 야간 모드, 화면 돋보기, 클립보드, 외부 저장 장치 등 세션 편의 기능 |
| [RUNTIME-RECOVERY.ko.md](RUNTIME-RECOVERY.ko.md) | 기본 앱·날짜와 시간·자동 잠금·자동 전원 등 런타임 상태 및 복구 연동 |
| [NATIVE-SLEEP-GUARD.ko.md](NATIVE-SLEEP-GUARD.ko.md) | `marshmallow-daemon --native-sleep-guard` 외부 절전 감시 실험 기능 |
| [LAPTOP.ko.md](LAPTOP.ko.md) | `laptop.py` 기반 노트북 독립 세션·전용 컴포지터 통합 설치 및 복구 안내 |
| [TOUCH-SESSION.ko.md](TOUCH-SESSION.ko.md) | `touch_session.py` 사용자 데이터 폴더 설치(`--standalone` 포함) 안내 |
| [UPDATES.ko.md](UPDATES.ko.md) | 설치 상태 확인(`status`) 및 베타 번들 업데이트(`update`) 절차 |
| [UPDATE-RECOVERY.ko.md](UPDATE-RECOVERY.ko.md) | 독립 셸 업데이트 체크포인트 및 롤백 복구 기획·CLI |
| [companion-shell/README.ko.md](../companion-shell/README.ko.md) | Quickshell 터치 셸 실행(`start.sh`), `--doctor` 환경 점검 및 구성 요소 |

## 3. 전용 Wayland 컴포지터 (`compositor/`)

| 문서 | 다루는 내용 |
| --- | --- |
| [COMPOSITOR.ko.md](COMPOSITOR.ko.md) | Smithay 0.7 기반 `marshmallow-compositor` 설계·프로토콜·0~6단계 로드맵 종합 규격 |
| [compositor/README.ko.md](compositor/README.ko.md) | **하위 폴더**: 외부 컴포지터 비교 평가, 화면 낭독기(Orca), `text-input-v1`, 스냅 그룹·Overview·통합 탐색 |
| [compositor/VKMS-TEST.ko.md](../compositor/VKMS-TEST.ko.md) | VKMS 가상 디스플레이 기반 DRM/KMS 검증 안내 |
| [compositor/NATIVE-TWO-SCREENS-VM.ko.md](../compositor/NATIVE-TWO-SCREENS-VM.ko.md) | QEMU 2화면 게스트 기반 네이티브 KMS·입력 검증 안내 |
| [compositor/PROVENANCE.md](../compositor/PROVENANCE.md) | Smithay 예제 파생 출처 및 GPL-3.0-or-later 경계 기록 |

## 4. 휴먼 인터페이스 가이드라인 (HIG) · 테마 · 모션

| 문서 | 다루는 내용 |
| --- | --- |
| [DESIGN.ko.md](DESIGN.ko.md) | **Marshmallow HIG 마스터 포털** (Chapter 1~5 및 화면 조립 템플릿 연결) |
| [design/](design/FOUNDATIONS.ko.md) | **하위 폴더 (`docs/design/`)**: [1. 기초](design/FOUNDATIONS.ko.md) · [2. 모션](design/MOTION.ko.md) · [3. 부품](design/COMPONENTS.ko.md) · [4. 패턴·접근성](design/PATTERNS-AND-A11Y.ko.md) · [5. 한국어 UX 문구](design/UX-WRITING.ko.md) · [템플릿](design/TEMPLATES.ko.md) · [Atelier 조합](design/ATELIER-COMPOSITION.ko.md) |
| [스타일-가이드.html](스타일-가이드.html) | 브라우저에서 직접 눌러 보는 인터랙티브 디자인 토큰·부품 견본 (`source/build_guide.py` 생성) |
| [THEMES.ko.md](THEMES.ko.md) | 테마 공방(완성 테마 28종, 재질 14종, 토핑 10종, 효과 6종, 부위별 직접 조합) |
| [MOTION-RECIPES.ko.md](MOTION-RECIPES.ko.md) | 디저트 모션 스튜디오(리듬 × 디저트 질감 40조합, 세부 물리 조절) |
| [PERSONALIZATION.ko.md](PERSONALIZATION.ko.md) | 바탕 화면 위젯 11종, 다이나믹 아일랜드, 프리셋·백업 개인화 안내 |
| [TABLET-GESTURES.ko.md](TABLET-GESTURES.ko.md) | 터치·태블릿 스와이프 제스처, 취소 경계 및 두 창 배치([pairing](../companion-shell/pairing/INTEGRATION.md)) |
| [PERFORMANCE.ko.md](PERFORMANCE.ko.md) | 그래픽 품질 프리셋, 장시간 실행·메모리·지연 시간 측정 기준 및 누적 계측 기록 |
| [typography/README.ko.md](../typography/README.ko.md) | 나눔스퀘어라운드([상세](../typography/rounded/README.ko.md))·SUIT 한글 서체 구성 및 라이선스 |

## 5. 일상 도구 · 네이티브 앱 · 호환 계층 · AI

| 문서 | 다루는 내용 |
| --- | --- |
| [EVERYDAY-TOOLS.ko.md](EVERYDAY-TOOLS.ko.md) | 제어 센터 빠른 도구 탭, 화면 캡처(`grim`/`slurp`·포털·KWin) 사용법 |
| [WEATHER.ko.md](WEATHER.ko.md) | 날씨 위젯(Open-Meteo·오프라인 장면) 및 애니메이션 배경 |
| [NOTIFICATION-CENTER.ko.md](NOTIFICATION-CENTER.ko.md) | 독립 세션 자체 알림 서버 및 Plasma 알림 이력([위젯 구성](../companion-shell/notification-center/README.ko.md)) 연동 |
| [APP-LAB.ko.md](APP-LAB.ko.md) | 앱 아이콘 생성기(배지·각인·이니셜 SVG) 및 Qt/GTK3 앱별 외형 프로필([앱 실행 조건](../companion-shell/app-launch/integration.md)) |
| [MALLOWKIT-GUIDELINES.ko.md](MALLOWKIT-GUIDELINES.ko.md) | 멜로우킷 공식 UI 가이드와 [실행용 템플릿](../examples/mallowkit/README.ko.md) |
| [MALLOWKIT-LAYOUT-REFERENCES.ko.md](MALLOWKIT-LAYOUT-REFERENCES.ko.md) | 다른 앱의 배치·재배치 사례와 마시멜로에 적용하는 기준 |
| [MALLOWKIT-ARCHITECTURE.ko.md](MALLOWKIT-ARCHITECTURE.ko.md) | 앱·셸 공통 입력과 재질, 설치 계약 및 나머지 UI 이관 기준 |
| [NATIVE-APPS.ko.md](NATIVE-APPS.ko.md) | 네이티브 앱(`apps/native/` 카탈로그 18종) 및 `MallowKit` 기획·Files 표준 휴지통 ([구현 안내](../apps/native/README.ko.md)) |
| [APP-LAYOUT-BLOCKS.ko.md](APP-LAYOUT-BLOCKS.ko.md) | 과자집 공방 블록 격자 화면 조립(`BlockLayout.js`) 및 JSON 스키마(`docs/schemas/`) |
| [MALLOW-COMPAT.ko.md](MALLOW-COMPAT.ko.md) | `apps/compat/` 통합 앱 호환성 플래너·CLI 종합 안내 ([세부 계약 폴더 `docs/compat/`](compat/README.ko.md)) |
| [AI-PROVIDERS.ko.md](AI-PROVIDERS.ko.md) | `mallow_agent` OpenAI opt-in 키 등록(`secret-tool`) 및 패널 실행 ([세부 기획 폴더 `docs/ai/`](ai/README.ko.md)) |
| [앱 스타일 안내](../apps/README.ko.md) | [Qt Widgets](../apps/README.ko.md) · [GTK 3](../apps/gtk3/README.ko.md) · [Firefox·Chromium](../apps/browser/README.ko.md) 테마 적용 |

## 6. 레거시 호환 · 기술 연구 · 과거 아카이브

| 폴더 / 문서 | 다루는 내용 |
| --- | --- |
| [GETTING-STARTED.ko.md](GETTING-STARTED.ko.md) | 기존 KDE Plasma 6 그래픽 시작 도구(`start-here.desktop`) 초보자 안내 (제거 예정 경로) |
| [legacy-plasma/README.ko.md](legacy-plasma/README.ko.md) | **하위 폴더**: 제거 예정인 KDE Plasma 6 / KWin / Aurorae 전용 문서 5종 |
| [research/README.ko.md](research/README.ko.md) | **하위 폴더**: 공개 기술 연구 01~72번, 백로그, `THIRD_PARTY.md` MIT 알고리즘 이식 검증 기록(총 90편) |
| [archive/README.ko.md](archive/README.ko.md) | **하위 폴더**: 과거 시점별 코드 리뷰·인수인계(`HANDOFF-2026-12-06`)·웨이브 합성 기록 및 병렬 PR 메모 도메인별 통합본 7종 |
| [.agents/README.ko.md](../.agents/README.ko.md) | 프로젝트 공용 AI 에이전트 스킬 13종 구성 및 잠금 해시 검증 안내 |
