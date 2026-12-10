# Recent Open Ownership

최근 파일 카드와 런처는 선택한 기록의 ID를 helper에 전달하지만 응답에서 일반 file URI만 검사했다. 서로 다른 파일 경로 또는 폴더가 돌아오더라도 외부 앱을 열 수 있었다. 또한 BridgeProcess.running이 false가 되는 알림은 finished 이전에 전달되므로 새 요청이 기존 요청의 kind/generation/recordId를 덮어쓸 수 있었다.

- Python pathlib.Path.as_uri()와 동일한 UTF-8 percent encoding을 선택 경로에서 계산하고 전체 URI를 비교한다. 한글, 결합 문자, 공백, %, #, Linux의 대소문자를 보존한다. 비정규 인코딩 또는 다른 경로는 거부한다.
- 각 경로의 operation은 helper 종료 후 응답을 처리할 때까지 유지한다. 요청 종류와 세대, recordId 또는 선택 row/path는 하나의 snapshot에 속한다. 런처는 선택한 row object와 필드도 재확인한다.
- 실제 외부 앱 열기 성공을 주장하지 않는다. 파일 시스템의 TOCTOU 또는 symlink 자체의 lifetime은 이 UI 경계의 해결 범위가 아니다.
- Node regression 및 Qt 카드/런처의 잘못된 URI와 정상 인코딩 regression을 추가했다. 실제 Wayland 런타임 검증은 CI에서 수행해야 한다.
