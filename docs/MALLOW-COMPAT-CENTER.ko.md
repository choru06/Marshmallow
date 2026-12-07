# Mallow Compat — 독립 앱 센터 MVP

#550 통합 후보 위의 소스 checkout용 GUI. PySide6 Qt Quick과 기존 MallowKit 사용. 기존 설치 번들/desktop entry/셸 런처를 변경하지 않는다. 저장소 root에서 일반 사용자로 실행:

    python3 -B -m apps.compat.center

테마/글꼴/접근성/모션 설정은 기존 AppHost를 사용한다. 내 앱/엔진/등록 탭, 명시적 새로고침, 가상화 ListView, 앱 등록 및 실행 계획 확인. 초기 화면은 데이터 조회하지 않으며, 사용자 요청에 한 번씩 worker에서 catalog/prefix/PATH를 조회한다. 등록은 실행이나 설치가 아니다. 등록 후 명시적 새로고침이 필요하다. engine 명령 발견은 호환성 검증이 아니다. 관리 prefix 상태는 구조만 표시한다.

실행 확인은 60초 단일 사용 token, 계획 SHA-256 비교. 갱신/새 계획/취소 시 이전 승인은 폐기. 확인 후 동일 계획인지 재검증하고 QProcess.startDetached로 고정 Python 모듈과 등록 ID/digest만 전달한다. child는 catalog와 plan identity를 다시 읽어 검증하고 기존 core.execute를 사용한다. digest는 보안 인증이 아니다. 같은 UID 외부 수정/TOCTOU까지 방어하는 샌드박스가 아니다. 일반 사용자만. 실행 요청 전달은 앱 구동 성공이 아니며 이후 앱 상태/반환코드는 GUI에서 확인하지 않는다. GUI 종료 시 실행한 앱을 정지시키지 않는다. 실행 승인 취소 시 앱은 시작하지 않는다. 앱 등록 이후 기존 catalog의 file identity/recipe/prefix lock 경계를 유지한다.

자동 엔진 다운로드/설치, 그래픽 DLL 교체, 백업, 레시피 편집, 측정 시작, scope 실행, 앱 제거, 런처/패키지 연동은 이 MVP UI에 연결하지 않았다. 기존 통합 CLI 사용 가능. 새 worker는 앱 센터 프로세스 내에서 요청 시만 생성되며 별도 상주 데몬/주기적 조회 없음. OS 파일 I/O 지연 시 worker가 지연될 수 있으며 작업 중 창 닫기를 막는다. 기존 MallowKit 테마 watcher는 유지한다.

검증: 순수 controller tests(compat CI) 및 실제 Qt Quick offscreen 별도 workflow. 실제 Wine/Waydroid 프로그램의 구동, desktop 환경/패키징, 시각적 및 접근성 실기기 검증은 별도. 테스트에서는 실제 외부 앱 실행 대신 starter mock.
