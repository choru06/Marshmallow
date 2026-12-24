# MallowKit 시작 예제

저장소 루트에서 [네이티브 앱과 같은 환경](../../apps/native/README.ko.md)으로 실행하세요.
Python 3.10 이상과 PySide6-Essentials(권장 6.12.1)가 필요합니다. 셸 설치나 앱 등록은 필요 없습니다.

```sh
python3 -B examples/mallowkit/run.py list-detail
python3 -B examples/mallowkit/run.py settings-form --dark --high-contrast --reduced-motion
```

두 예제 모두 `--dark`, `--high-contrast`, `--reduced-motion`을 따로 선택할 수 있습니다.

## 산책 수첩 · 목록과 상세

1. 산책길을 고르고 준비물을 체크하거나 한 줄 메모를 적으세요. 창을 넓히면 목록과 상세가 나란히 나타납니다.
2. **배치 편집**을 누르세요. **준비물** 옆의 **이동**을 손가락이나 마우스로 끌어 **걸을 길**의 위쪽 절반에 놓으면
   준비물이 맨 위로 갑니다. 다른 블록의 위쪽이면 앞, 아래쪽이면 뒤에 선이 보입니다. 놓기 전에는 순서가 바뀌지 않습니다.
   목록 가장자리에 머물면 스크롤됩니다. 목록 밖에 놓으면 이동을 취소합니다.
3. 키보드를 쓰면 Tab으로 **이동**에 초점을 두고 Enter 또는 Space로 집으세요.
   위아래 키로 위치를 고른 뒤 Enter 또는 Space로 놓습니다. 초점은 옮긴 블록에 남습니다.
   집은 상태에서 Esc를 누르면 그 이동만 취소합니다.
4. **완료**는 이 창에서만 배치를 적용합니다. **취소**나 편집 중의 Esc는 편집을 시작할 때의 순서로 돌아갑니다.
   **기본 배치**를 누른 뒤 **완료**하면 원래 순서로 돌아갑니다. 순서를 바꿔도 길마다 기록한 내용은 남습니다.

## 산책 초대장 · 설정 폼

모임 이름을 쓰고 준비물 안내를 넣을지 고른 뒤 **미리 보기**를 누르세요.
이름이 비면 버튼이 비활성화됩니다. 실제로 초대장을 보내지 않습니다.
두 예제 모두 내용과 배치를 앱 설정에 저장하지 않습니다. 창을 닫으면 초기화됩니다.

## 내 화면으로 바꾸기

- [run.py](run.py)는 실제 `AppHost`의 테마를 [StarterWindow.qml](StarterWindow.qml)에 넘깁니다.
  [SettingsForm.qml](SettingsForm.qml)을 복사해 새 폼을 만들고 `SCREENS`에 등록하면 같은 방식으로 실행할 수 있습니다.
- [ListDetail.qml](ListDetail.qml)의 `blocks`에 고유하고 변하지 않는 `id`, 번역 가능한 `title`,
  로컬 `Component`인 `body`를 추가하면 새 블록도 이동과 초기화에 참여합니다.
  데이터는 화면 모델에 두고 [EditableStack.qml](EditableStack.qml)에는 순서만 맡기세요.
  [LayoutOrder.js](../../companion-shell/mallow-kit/LayoutOrder.js)의 `targetAt`으로 실제 블록의 크기와
  손가락 위치를 대조하고, 놓을 때만 `place`로 기준 ID의 앞이나 뒤에 넣습니다.
  외부 QML을 불러오거나 [2차원 배치 문서](../../docs/APP-LAYOUT-BLOCKS.ko.md)를 읽고 쓰지 않습니다.
- 폭은 `MallowAdaptivePane`과 공통 그리드 열 수, 테마의 터치 크기·여백으로 정합니다.
  [StarterScroll.qml](StarterScroll.qml)은 짧은 창에서도 키보드 초점을 보이게 합니다.

## 화면 없이 확인하기

```sh
python3 -B examples/mallowkit/smoke.py
```

임시 홈에서 Qt의 오프스크린·소프트웨어 렌더러를 사용합니다. 좁은 창과 넓은 창의 전환,
고대비, 마우스·모의 터치 드래그, 키보드로 집고 놓기, 취소·초기화, 한글 조합과 폼 입력을 검사합니다. 실제 터치 기기나 GPU 검증을 대신하지 않습니다.
