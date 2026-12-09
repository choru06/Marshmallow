# Sugar Cover Seat — 진행 중인 일의 고정된 표지 자리

기준: `da4bce187ead90236a5bd12cf4e152bbd63aafb8`. compact Island에서 기존 18px glyph와 24px artwork가 각각 RowLayout의 참여 여부를 바꾼다. 비동기 이미지가 준비/해제될 때 같은 곡의 제목과 우측 스펙트럼/텍스트 공간이 6px씩 재배치되며, 특히 제한 폭의 한글 제목은 줄임 경계까지 달라진다.

## 구현
- [Apple HIG Motion](https://developer.apple.com/design/human-interface-guidelines/motion) 및 HIG의 고정 기하·중단 연속성 적용. 실제 미디어 상태일 때부터 24px의 한 자리를 확보하고, glyph는 18px로 가운데에 둔다. 나중에 그림이 준비되면 동일 위치에서 기존 arrival motion으로 전환한다.
- 다른 활동은 기존 18px, 타이머의 18px dial은 별도 기존 경로 유지. availableHeight에 맞춰 paint 크기를 제한한다. zero slot의 preload 금지, 기존 URL/사용자 정책·숨김·MPRIS state를 유지. 터치 영역·pill target size와 스펙트럼 owner를 변경하지 않는다.
- 별도 타이머·텍스처·셰이더·애니메이션 추가 없음. 새 slot은 glyph와 artwork의 기존 paint를 정렬하는 한 Item이다.

## 검증
- 원격 JS 및 기존/신규 테스트 본문 V8 실행: RED 1 → GREEN 3 tests / 131391 assertions. Node runner 자체는 미실행.
- Qt island fixture에 실제 local artwork ready/empty 양방향에서 48/32 높이의 제목 좌표·폭, inputWidth 및 hidden source 회귀 추가. Qt 런타임/실기기/전체 CI 미실행.
