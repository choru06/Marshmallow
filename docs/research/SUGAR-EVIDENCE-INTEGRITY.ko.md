# Sugar evidence integrity

기준 main `5ed64bdd450ad357ff477ae33d0d79a10ccd4a2f`에서 실제 CI 실패를 재검토했다. Weather 48172441040 및 State Marks 48179046413은 Python 문자열 포맷에서 QML 내부 percent를 해석하여 baseline부터 실패했다. Reading Seal 48180294412는 성공으로 표시되었으나 artifact의 제목·본문이 빠졌고 job 147881129362에서 theme/center undefined 관련 TypeError 다수가 발견되었다. 이전 Draft에 각각 수정했으나 main이 별도 병합으로 이동해 수정이 포함되지 않았다.

- 여섯 개 실제 QML fixture 모두 명시적 URI marker만 바꾼다. QML % 연산자/백분율 문구와 경로 인코딩을 보존한다.
- required property와 동일한 fixture ID의 자기 참조를 제거한다. 실제 설정/알림/날씨/타이머 모델을 참조한다.
- raw QQmlEngine warnings를 stage별 JSON으로 보존한다. setup 또는 capture 중 TypeError, ReferenceError, binding loop 등은 evidence job을 실패시킨다. 비바인딩 경고는 그대로 기록하며 실패를 숨기지 않는다. PNG/MP4가 생성되었다는 사실만으로 승인하지 않는다.
- Qt 없는 순수 Python contract 테스트를 6개 paired workflow에서 설치 전 실행한다. 공통 helper/test 변경도 경로 trigger에 포함한다.
- CI 147876744911에서 확인된 HabitProgress.js의 누락을 start.sh의 실제 runtime inventory에 등록한다. doctor는 기존 inventory를 사용하므로 새로운 예외를 만들지 않는다.
- #1248 후속 runtime CI 147871281988에서 창 상태 등 137개 테스트 통과 후 recovery UI process exit 139가 발생했다. 이 문제는 원인이 확정되지 않아 -X faulthandler 및 verbose 테스트로 다음 실패 시 Python stack 및 마지막 테스트를 수집한다. segfault 자체를 수정했다고 주장하지 않는다.

기존 상태 정책과 제품 코드에는 손대지 않는다. 실제 Qt 재실행은 별도 확인 필요.

## 역사적 기준판 재검증
현재 main 기준의 paired 작업은 검증 코드의 차이만 비교할 수 있으므로, 새로운 historical workflow는 원래 기준 SHA 8c1df618...과 Weather/State Marks/Reading Seal의 원본 feature head를 각각 고정하여 동일한 개선된 fixture를 실행한다. unrelated merge로 시각 변화가 섞이지 않는다. 원본 feature head에서 runtime inventory 누락 등은 별도이며 이 workflow는 실제 QML 장면만 검증한다. raw diagnostics와 source_commit을 함께 남기며 결과가 나오기 전까지 시각 승인하지 않는다.
