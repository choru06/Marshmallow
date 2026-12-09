# Sugar Evidence Bridge — 타입 변환과 공통 시각 검증 복구

기준 main `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 실제 CI에서 두 독립 결함 확인: #1689 run 48272177022 및 #1695 run 48273506461의 공통 template 검증이 render_sugar_type_fit.py의 구형 %s import 및 self-binding 때문에 차단됨. #1707 run 48300032680은 생성된 ToolField_QMLTYPE_* 포인터를 PySide가 변환하지 못해 Qt 실행 중 실패함.

- 모든 기존 fixture와 동일한 render_scene URI 치환 및 명시적 fixtureTheme ID 사용.
- Qt 시각 트리에서 실제 QQuickItem을 objectName으로 찾고, popup state 및 geometry는 QML 내부의 primitive bool / JSON string을 통해 전달. 타입별 C++ converter 등록에 의존하지 않음.
- Type Fit workflow 자체도 Qt 설치 전 공통 fixture 검사를 실행. 기존 증거 수집 경로, baseline/candidate 동일 입력, font stress/RTL/실제 키보드 취소 유지.
- 기준/수정본에 공통 template 검사와 bridge 소스 검사를 적용하여 4개 조건 RED→GREEN 확인. 로컬 PySide6 부재 및 GitHub DNS 제한으로 실제 Qt 런타임 미실행. CI 성공 및 증거 파일 확인 전 통과 주장 금지.
