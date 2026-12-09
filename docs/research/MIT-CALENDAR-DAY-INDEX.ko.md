# 월 달력의 civil-day 인덱스 — 2026-12-10

기준 `89803b18d0a8aba6cf74be668e802a0a3b59988d`. [Howard Hinnant/date v3.0.3 date.h](https://github.com/HowardHinnant/date/blob/5bdb7e6f31fac909c090a46dbd9fea27b6e609a4/include/date/date.h)의 파일별 MIT 저작권 전문 및 to_days 산술을 직접 재확인. 이미 같은 commit에서 이식된 `CivilDate.js`를 재사용하므로 외부 구현 복제나 신규 의존성 없음. 해당 파일에 여섯 저자 고지와 MIT 전문을 보존한다.

`CalendarWidget.qml`의 readonly civilGrid는 monthGrid에서 생성된 42개 연속 날짜 슬롯이다. 생성 시 이미 계산한 dayNumber와 weekdayNumber를 사용해 시작 civil day를 기록한다. selectionIndex는 날짜 번호 차이로 직접 슬롯을 계산하고 대상 셀의 실제 날짜 번호를 확인한다. 날짜 범위를 벗어난 null 셀은 선택되지 않는다. Legacy grid는 처음 일치하는 슬롯을 찾아 기존 계약 유지. 생성된 grid는 기존 readonly 모델처럼 수정하지 않는 것이 전제. Gregorian year 범위, DST/현지 날짜 처리, 순서, 실제 QML 코드, 디자인 토큰, GPL 경계 불변.

## 검증

- 실제 GitHub JS source에서 pragma/import만 제거한 V8 Function harness. 기존 test_calendar_grid.js 및 추가 테스트 본문 실행: 기준 3/4 → 후보 4/4, 136479 assertions. 원래 마지막 셀 선택 시 formatIso 43회 → 0회. Pacific/Apia subprocess 테스트는 V8에서 미실행; 기존 Node test를 그대로 보존.
- 840개 월·첫 요일 조합에서 전체 셀 배열과 leading 정확 일치. 연도 1/9999, 윤년, null 및 legacy duplicate 검증.
- 96개의 마지막 유효 셀 선택을 50회 반복(4,800 selections/batch), 31 alternating pairs, 3 warmup; V8 Date.now 1ms 해상도. p50/p95(ms): 96/113 → 6/7. 원시 배열: `{"baseline":[113,107,103,98,95,98,100,91,90,92,93,96,101,96,93,98,100,91,95,91,119,91,96,98,105,93,102,90,97,98,94],"candidate":[6,6,6,6,6,6,5,6,6,5,6,7,6,7,5,6,6,7,6,6,6,5,6,6,6,6,6,6,6,6,6]}`. 선택 함수만의 마이크로벤치마크로 실제 프레임 시간이나 사용자 체감 개선을 의미하지 않는다.
- 재현: `node --test tests/test_calendar_grid.js`. 전체 Node/Qt CI 및 장치 검증 미완료. Draft.
