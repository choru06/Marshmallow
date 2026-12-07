# Mallow Compat — 독립 MallowKit 관리자 MVP

통합 PR #550 기반 stacked PR. main에 이미 병합된 기능이 아니다. 저장소 루트에서 Python/PySide6-Essentials(기존 native CI와 동일한 버전) 및 Qt 플랫폼 런타임을 준비한 뒤 실행한다.

    python3 -B -m apps.compat.gui

등록 앱 목록, 명시적 앱 등록, Wine 관리 환경의 구조 상태, 엔진 PATH 존재 여부를 확인한다. MallowKit 공통 테마/버튼/입력/확인창을 재사용하고 기존 셸 또는 다른 앱의 host/패키지/launcher를 수정하지 않는다. 독립 소스 실행 MVP이며 standalone 설치 번들/desktop entry는 아직 통합하지 않는다.

등록은 기존 Catalog.add를 호출하며 앱 실행/설치/자동 다운로드는 없다. 앱 선택 시 기존 Catalog.plan으로 읽기 전용 계획을 표시한다. 승인에는 일회성 token 및 60초 monotonic 유효 시간, 앱 ID/이름/엔진, 전체 실행 계획을 사용한다. 새로고침/다른 선택/창 비활성/숨김/취소에서 승인을 폐기한다. 실행 전 계획 전체가 달라지면 거부하고 core.execute가 실제 실행 전 기존 identity 및 관리 prefix lock을 검증한다. 계획은 argv/env를 JSON으로 표시하며 shell 명령 문자열을 생성하지 않는다. 같은 UID 외부 조작에 대한 보안 경계는 아니다.

목록 조회/등록/계획/실행은 단일 사용자 요청 작업 스레드에서 처리한다. 등록 성공 후 목록 갱신 실패를 등록 실패로 오인하지 않으며 성공 시 폼을 초기화한다. Qt signal로 결과를 전달하며 상시 polling, 주기적 엔진 검사, 자동 실행, 강제 종료 없음. 작업 중 창 닫기는 거부하고 실제 호출 반환까지 기다린다. 앱이 장시간 실행되는 경우 GUI가 다른 작업을 시작할 수 없는 MVP 제한이 있다. 실행 호출 반환은 전체 앱 종료 또는 호환성 증거가 아니다. 기존 엔진 실행 자체의 정상 동작은 차단하지 않는다.

그래픽 실제 설치, backup/restore GUI, 엔진 생성/초기화/연결 GUI, scope/에너지/PSI 시각화, launcher 및 배포 설치 통합은 후속. 기존 통합 CLI로 사용한다. root 실행 및 실제 앱 구동/Qt IME/Wayland 접근성 검증은 별도. GUI smoke CI는 offscreen Qt를 사용하며 실제 엔진을 실행하지 않는다. 별도 Qt 테스트는 지연된 승인 준비 중 비활성화, 승인 취소 및 작업 중 창 닫기 거부, 등록 후 갱신 실패 처리를 검증한다.
