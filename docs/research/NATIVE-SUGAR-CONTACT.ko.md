# Native Sugar Contact — 손끝이 기억되는 설탕막
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 셸 PressSurface의 검증된 contactRimPose를 네이티브 MallowButton/MallowTabButton에 공유합니다. 기존 중심형 rim은 누른 위치와 무관했으므로 정규화된 최초 passive contact를 기록, 실제 input plane/grab을 변경하지 않고 공통 pressure clock으로 좌/우·하단에서 빛과 눌림의 방향이 바뀝니다. 수평 gradient 1개는 center/idle에서 숨김, 기존 세로 rim 유지, 새 animation/Canvas/레이어 없음. primary/checked/keyboard focus·reduced motion·high contrast 정책과 0-strength/hidden에서는 효과를 끄며, 키보드 입력은 중심 fallback. 실제 위치는 영구 저장하지 않음.
검증: 실제 helper V8 1600 normalization 및 6400 policy 조합, 기존 shared lighting 좌우/하단/중심 검증. Node 및 실제 Gallery pointer/keyboard regression 추가. 로컬 Qt 부재로 actual Qt/CI/화면 및 입력 실측은 미완료. Draft.

## 전후 증거
기존 Native apps / MallowKit tactile-evidence를 확장하여 동일 실제 Gallery의 밝은/어두운 baseline과 candidate에서 left/centre/right/bottom 실제 QTest 접촉 PNG와 영상, 위치별 press/release frameSwapped 간격과 dispatch/readback 원시 표본을 수집합니다. 새 native rim이 존재하는 경우 접촉 좌표 오차 ≤0.05 및 좌우에서만 side rim 활성인지 검증합니다. baseline에는 해당 motion object가 없을 수 있습니다. 실제 CI·영상은 아직 실행/검토 전이며 GPU 시간이나 실기 입력 지연이 아닙니다.


## Wave 5B 통합 검증 (2026-12-09)
Qt 6.12.1에서 QtObject 안의 PointHandler를 생성 중 hostControl로 재부모화하면 Gallery 로딩이 segmentation fault로 종료되는 것을 최소 컴포넌트로 재현했다. passive observer를 실제 MallowButton/MallowTabButton의 자식으로 선언하고 공통 motion 객체는 관찰자 참조만 받도록 수정했다. 실제 버튼 좌/우 접촉과 중앙 키보드 fallback, hit plane 보존, reduced motion 전환 회귀 검사를 통과했다. 배포 목록에 MallowContact.js와 PlanningDiscardDialog.qml을 함께 유지했으며 설치된 번들 스모크 1개를 통과했다.

실제 `render_mallowkit_touch.py`를 밝은/어두운 테마 각각 실행했다. 두 실행 모두 Qt 6.12.1, QML warnings 0, frameCadenceComplete=true였으며 left/centre/right/bottom 8개 readback의 최대 정규화 좌표 오차는 0.004167 미만이었다. 좌/우 접촉에서만 side rim이 보임을 확인했고 PNG를 직접 확인했다. 수집기의 background PySide wrapper를 유지하여 긴 capture event loop 중 자식 wrapper가 무효화되는 문제도 수정했다. 산출물: `/tmp/w5-native-touch-f4wafthq/{light,dark}/report.json` 및 contact PNG/영상. offscreen software 렌더링 관측이며 실제 디스플레이·GPU·입력 지연 결과가 아니다.

최종 네이티브 통합 검사: Calendar 26, Tasks 22, Files 486, Notes 152, Reader 69, package 12, QML 212 = 979개 통과/0실패. QML 212개는 discovery와 같은 테스트 경로를 설정한 네 독립 프로세스에서 53개씩 실행했고 모두 exit 0, QML 진단 0이었다. 기존 QML 206개를 삭제하지 않고 새 회귀 6개를 추가했다. Notes 백업 테스트의 새 conflicts 반환값, Reader의 refresh(0) 호출을 보존했으며, 샘플러 clock mock 안에서 process_host가 처음 import되어 clock 참조가 유출되는 테스트 순서 의존성도 RED 2실패→GREEN 3통과로 수정했다. 담당 Node 9개 및 설치 번들 스모크 1개도 통과했다. 전체 루트 Node 확장 검사 1128통과/12실패(AppLab transport 8, profile queue 2, pairing 1, timer 1), native JS 확장 검사 14통과/1실패(PDF viewport)는 담당 파일 밖 인계 사항이다. 따라서 저장소 전체 GREEN을 주장하지 않는다.

CI 인계: native-apps.yml에서 test_calendar_search_lazy.py를 포함하도록 test_calendar*.py discovery로 변경하고, test_planning_close.js/test_reader_focus_transition.js/test_reader_navigation.js/test_task_checklist_editor.js와 루트 test_mallow_contact.js/test_note_body_reveal.js를 Node 단계에 추가한다. 새 루트 두 파일은 push/pull_request path filter에도 포함한다. check.yml의 기존 tests/test_*.js wildcard에는 이미 포함된다. 워크플로 파일은 수정하지 않았다.
