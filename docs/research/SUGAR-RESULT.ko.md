# Sugar Result — 계산 결과와 복사 의도의 일치
기준 8c1df618aee53ad01af8330087ff28e29db6db86. ToolResult는 단위·비율·정산·글자 수·무작위·색상 계산의 공통 표면입니다. 기존 클릭은 release 시점의 copyValue를 그대로 내보내므로 누른 뒤 계산이 갱신되거나 같은 값으로 복구되어도 최초에 본 의미와 다른 결과를 복사할 수 있습니다.
- press 시 표시값, 세부 설명, 접근성 단위/label, 실제 payload를 함께 고정. 변경 또는 일시 철회는 단조 invalidation. 재진입 및 publish 시점 revision 재검증, fresh keyboard/accessibility click 지원.
- 기존 버튼 자리에 '다시 복사'와 접근성 안내를 표시. 별도의 팝업이나 타이머, 허위 성공 메시지 없음. 기존 소유자만 실제 복사를 수행. 숫자 글꼴의 tabular features로 지원 글꼴에서 자릿수 변동에 따른 흔들림 감소.
- baseline 실제 클릭 표현식은 바뀐 payload 99를 전송. 후보 V8 실제 QML 함수 14개 상태 사례 통과. Node 회귀, 실제 Qt Quick 입력 회귀 추가. Qt 및 CI 실행 전 Draft. 표시 시점과 clipboard의 OS 내부 원자성을 보장하는 것은 아닙니다.
