# Files의 표준 홈 휴지통

**장소 → 휴지통**에서 **표준 홈 휴지통**으로 바꾸면 현재 창에서 승인한 이후 이동에 사용합니다. **마시멜로 전용**을 다시 선택하면 기존 전용 기록을 열 수 있습니다. 저장소 선택은 현재 창에만 적용됩니다.

표준 저장소는 사용자 홈 안의 `$XDG_DATA_HOME/Trash`이며 기본값은 `~/.local/share/Trash`입니다. [freedesktop.org 휴지통 규격](https://specifications.freedesktop.org/trash/latest/)에 따라 `files/`에는 파일, `info/`에는 원래 경로와 삭제 시각을 담은 `.trashinfo`를 저장합니다. Files가 복원에 필요한 원본과 부모 폴더 신원도 함께 기록합니다.

## 이동과 복원

현재 사용자가 소유한 단일 링크 일반 파일을 같은 파일시스템 안에서 이동합니다. 확인은 현재 탭과 표시 목록, 선택된 저장소에만 적용됩니다. 파일 이름이 충돌하거나 원래 폴더의 신원이 바뀌면 휴지통 기록이 유지됩니다. 표준 저장소에서 Files가 만든 항목을 표시하고 복원합니다.

파일을 옮기기 전에 복구 기록을 동기화하고, 덮어쓰기 없는 이름 이동 후 결과를 확인합니다. 이동 뒤 경로 확인이나 동기화에 실패하면 상태를 확인하라는 안내를 표시합니다. 다시 이동하기 전에 원래 경로와 휴지통을 확인합니다. 손상되거나 미완료된 항목의 기록도 보존합니다.

## 변경 검증

```sh
python3 -B -m unittest discover -s apps/native/tests -p 'test_files*trash*.py' -v
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -B -m unittest discover -s apps/native/tests -p test_qml.py -k trash -v
```
