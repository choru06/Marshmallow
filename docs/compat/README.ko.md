# Mallow Compat 세부 계약 (`docs/compat/`)

[상위 문서 목차](../README.ko.md) · [Mallow Compat 종합 안내 (MALLOW-COMPAT.ko.md)](../MALLOW-COMPAT.ko.md)

`apps/compat/` 앱 호환성 플래너·실행 계층의 단계별 세부 계약과 자원·엔진 관리 문서입니다.

| 문서 | 다루는 내용 |
| --- | --- |
| [MALLOW-COMPAT-RESOURCES.ko.md](MALLOW-COMPAT-RESOURCES.ko.md) | 런타임 수명, 메모리 예산(`budget`), 전력 관리 계약 (Phase 0.1) |
| [MALLOW-COMPAT-CATALOG.ko.md](MALLOW-COMPAT-CATALOG.ko.md) | 실행 파일 헤더 검사(`inspect`) 및 로컬 앱 카탈로그 등록·실행 (Phase 0.2) |
| [MALLOW-COMPAT-INVENTORY.ko.md](MALLOW-COMPAT-INVENTORY.ko.md) | Flatpak(사용자/시스템)·Waydroid 명시적 설치 출처 조회 (Phase 0.3) |
| [MALLOW-COMPAT-PREFIXES.ko.md](MALLOW-COMPAT-PREFIXES.ko.md) | Wine 전용 실행 환경(prefix) 생성·격리·목록 관리 (Phase 0.4~0.5) |
| [MALLOW-COMPAT-RECIPES.ko.md](MALLOW-COMPAT-RECIPES.ko.md) | 앱별 Wine 호환성 레시피 및 환경 변수·DLL 오버라이드 규격 (Phase 0.6) |
| [MALLOW-COMPAT-ENGINES.ko.md](MALLOW-COMPAT-ENGINES.ko.md) | 로컬 Wine 엔진 버전 탐색 및 연결 (Phase 0.7) |
| [MALLOW-COMPAT-GRAPHICS.ko.md](MALLOW-COMPAT-GRAPHICS.ko.md) | DXVK / VKD3D-Proton 그래픽 변환 계층 구성 (Phase 0.8) |
| [MALLOW-COMPAT-BACKUP.ko.md](MALLOW-COMPAT-BACKUP.ko.md) | 오프라인 Wine 환경 아카이브 백업 및 복원 검증 (Phase 0.9) |
| [MALLOW-COMPAT-SCOPES.ko.md](MALLOW-COMPAT-SCOPES.ko.md) | 명시적 systemd 사용자 scope 실행 및 계측 기반 |
| [MALLOW-COMPAT-MEASUREMENT.ko.md](MALLOW-COMPAT-MEASUREMENT.ko.md) | 명시적 프로세스 집합 메모리(PSS/RSS) 계측 |
| [MALLOW-COMPAT-PRESSURE.ko.md](MALLOW-COMPAT-PRESSURE.ko.md) | 호스트 자원 압력(PSI/메모리 여유량) 읽기 전용 진단 |
| [MALLOW-COMPAT-ENERGY.ko.md](MALLOW-COMPAT-ENERGY.ko.md) | 기기 배터리 에너지 변화량 계측 |
| [MALLOW-COMPAT-GUI.ko.md](MALLOW-COMPAT-GUI.ko.md) | `MallowKit` 기반 앱 센터(`compat`) 그래픽 관리자 MVP |
| [MALLOW-COMPAT-INTEGRATION.ko.md](MALLOW-COMPAT-INTEGRATION.ko.md) | Phase 1 통합 검증 후보 사용 계약 및 경계 기록 |
