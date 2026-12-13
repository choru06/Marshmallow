# Mallow Compat — Phase 1 통합 검증 후보

원본 PR 8개를 동일 main a976818 기준에서 변경 경로와 Git blob을 대조하여 결합한다. 원본 head를 추가 parent로 포함하여 실제 ancestry를 보존한다. 개별 PR/브랜치/main은 수정하지 않는다. 이 후보를 병합하면 해당 기능이 함께 들어가므로 개별 PR의 중복 병합을 피해야 한다. CI 및 리뷰 후 병합 방법을 결정한다.

| PR | head | 기능 |
| --- | --- | --- |
| #480 | 6fdf0af | 설치 Wine 엔진 연결 및 버전 |
| #487 | f508af7 | 그래픽 DLL 검사·계획 |
| #503 | 59020c6 | offline 백업·새 이름 복원 |
| #513 | 0e94b4c | cgroup/PSI |
| #522 | adda92a | 에너지 |
| #525 | 43002a7 | PSS/CPU |
| #533 | 2e1b6a6 | APK EOCD 검사 수정 |
| #541 | 6c92c9f | 사용자 scope |

## 단일 CLI

    python3 -B -m apps.compat --help
    python3 -B -m apps.compat graphics --help
    python3 -B -m apps.compat backup --help
    python3 -B -m apps.compat pressure --help
    python3 -B -m apps.compat energy --help
    python3 -B -m apps.compat measurement --help
    python3 -B -m apps.compat scopes --help

기존 doctor/budget/inspect/inventory/catalog/prefix/plan/run 및 개별 모듈 CLI는 호환 유지. 신규 명령은 고정 allowlist에서 필요할 때만 모듈을 import하고 원래 parser, 인수, 반환 코드 및 기능별 승인 경계를 사용한다. import 경로·쉘 명령을 사용자가 임의 제공하지 않는다. 기능을 호출하지 않으면 별도 초기화·샘플링을 하지 않는다.

## 단계별 계약

- [Wine 엔진](MALLOW-COMPAT-ENGINES.ko.md): 빈 관리 prefix에 한 번만 연결. 실제 ABI/배포본 전체의 검증 아님.
- [그래픽](MALLOW-COMPAT-GRAPHICS.ko.md): DLL 비교·계획만, 설치/교체 없음.
- [백업](MALLOW-COMPAT-BACKUP.ko.md): 사용자 offline 확인, 협력 lock, 새 이름만 복원. 엔진 연결된 환경은 아직 제외한다. 엔진 연결된 prefix를 백업·복원할 수 있다고 표시하지 않는다.
- [압력](MALLOW-COMPAT-PRESSURE.ko.md): 현재 프로세스의 보이는 cgroup/PSI 및 advisory.
- [전력](MALLOW-COMPAT-ENERGY.ko.md): 전체 기기 에너지이며 앱 귀속 아님.
- [프로세스](MALLOW-COMPAT-MEASUREMENT.ko.md): 명시적 고정 PID 집합, 표본 피크.
- [scope](MALLOW-COMPAT-SCOPES.ko.md): 등록된 관리 Wine/AppImage 한정, 실제 앱 전체 소유권/유휴 여부 증명 아님.

교차 회귀: 실제 binding marker/sidecar를 backup이 거부; recipe 변경 시 scope digest가 바뀌고 stale 계획 실행 차단; 같은 prefix 공유 lock에서 backup/graphics 거부; 새 이름 복원 시 기존 엔진/등록을 복제하지 않음. 단일 CLI의 인수/코드 보존 및 lazy import 테스트 포함. 모든 독립 단위 테스트와 함께 통합 CI를 수행한다. 실제 systemd user session, Wine/Waydroid/GPU 및 배터리 실측은 별도 출시 gate다. 자동 설치, 자동 종료, 정책 변경, 상주 daemon 및 GUI는 이번 범위 밖.
