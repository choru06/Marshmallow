# Sugar Palette Proof — 실제 읽기 크기와 대비의 증거

색 비교 `AccentPreview`는 글꼴 줄바꿈(`WrapAtWordBoundaryOrAnywhere`), 글자 높이에 따라 커지는 선택·확인 표면, 실제 `TextMetrics` 기반 `minimumReadWidth`로 큰 글씨에서도 견본을 잘라내지 않습니다. `ThemeStudio`는 이 폭으로 밝음·어두움 비교를 2→1열로 전환합니다.

- 대비 수치는 `contrastText`가 내림(0.1 단위)으로 표시합니다. 4.49가 4.5로, 6.99가 7.0으로 올림되지 않으며, 범위 밖 값은 `—`로 표시합니다. 이 값은 강조색의 최소 대비이며 전체 테마의 접근성 인증이 아닙니다.
- 기존 `ThemeCatalog` 색 해석, 대비 원값, draft 저장 계약은 그대로이며 새 clock/Canvas는 없습니다.
- 회귀: `tests/test_accent_preview_proof.js`(1.000~21.000 전수 대비 표기 스윕), `tests/qml/tst_appearance.qml`의 좁은 폭 줄바꿈·무절단·대비 표기 검사.
- Node 검사는 실행했습니다. Qt/CI/실제 화면 검증은 별도입니다.
