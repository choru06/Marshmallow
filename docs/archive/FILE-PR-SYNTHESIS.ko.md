# Files 이전 PR 스택 통합 기록

기준 HEAD는 `3d6fad2e74096b6ea214a21e4365a862c1d33214`이다. 아래 브랜치의 전체 공통 조상 목록을 구한 뒤 각 조상→tip과 HEAD→tip의 담당 파일 diff를 비교했다. 브랜치 파일 전체를 현재 구현 위에 덮어쓰지 않았다.

| PR / tip 브랜치 | 고정 tip | HEAD와 공통 조상 | 통합 결정 |
| --- | --- | --- | --- |
| #468 `feat/native-files-safe-move` | `488de665` | `31f3ffed` | HEAD의 inode 고정, no-replace rename, 취소 및 게시 확인을 유지한다. copy-unlink 이동으로 대체하지 않는다. |
| #530–#555 `feat/native-files-copy-selection` | `e837d35c` | `05c58d26` | 배치·폴더 복사와 다중 선택 UI는 HEAD가 이미 포함한다. 현재 staging, sparse/kernel copy, 계획 재사용 및 부분 결과 계약을 보존한다. |
| #571 `feat/native-files-properties` | `bd2e66bc` | `a976818e` | 읽기 전용 속성 조회를 추가한다. 경로의 부모 symlink, 끝 슬래시 우회와 전역 시간 한도를 보강한다. |
| #589–#868 `improve/files-split-navigation` | `e6e83c09` | `a976818e` | HEAD의 독립 검색·정렬·탭 이동을 유지한다. 양방향 전송 UI와 원본 부모 신원 검증을 기존 복사/이동 엔진에 연결한다. |
| #643 `feat/files-reopen-closed-tabs` | `4f0c746b` | `a976818e` | 경로만 복원하던 HEAD/#868 대신 위치·앞뒤 탐색·검색·숨김·격자·유형 필터를 보존한다. 새 스캔, 실패 기록 제외와 최대 8개 기록은 함께 유지한다. 닫은 탭은 행·파일 신원을 보관하지 않는다. |
| #597 `feat/native-files-zip-extract` | `ec615d64` | `05c58d26` | 별도 ZIP 엔진을 복제하지 않는다. `files_zip.py`는 공유 archive 엔진에 위임하고 Files 취소 예외로 변환한다. |
| #859 `improve/archive-integrity-browser` | `b519280c` | `05c58d26` | 목록 탐색·CRC 검증은 HEAD의 `archive_catalog.py`, 생성·추출은 `archive_zip.py`를 그대로 재사용한다. 목록 조회와 CRC 통과를 구분한다. |
| #761–#850 `feat/files-preview-compact-inspector-and-resize-anchor` | `f44fc37a` | `c19e6973` | 큰 PNG의 스트리밍·progressive/box 축소, planar bins, alpha 가중 합, 반복 strip 재사용을 통합한다. compact inspector·resize anchor는 HEAD 구현을 재사용한다. |
| #764–#1062 `improve/native-reader-pagination` | `70477c82` | 아래 14개 | 선택 앱 런타임/카탈로그 및 대다수 앱 통합은 HEAD의 #1180–#1190으로 대체되어 제외한다. 전송 파일은 #868과 동일하므로 새 `files_transfer.py`를 추가하지 않는다. |

#1062의 공통 조상은 `6cfe9d9c`, `4f6fb319`, `b4f39ab6`, `3e908a60`, `114d069b`, `5c98d8c4`, `9affe764`, `d5785b60`, `256b6e53`, `2a522e57`, `dce29ec2`, `8ecc2c3d`, `5353859e`, `2d71bca9`이다. 담당 파일의 조상→tip 차이는 14개 기준 모두 동일했다. 원래 문서의 미통합 앱 수·Qt 미실행 상태는 현재 상태로 복사하지 않는다.

## 동작과 경계

- 속성은 선택한 일반 파일·폴더 또는 현재 폴더에서 연다. 파일 내용은 읽지 않는다. 탐색은 전체 5,000항목·깊이 32·2초로 제한하며, 취소와 제외·변경·한도 도달을 부분 집계로 표시한다. 파일시스템 호출 자체를 강제 중단하지는 않는다. 크기는 정밀도 손실 없는 십진 문자열이다.
- 분할 전송은 표시된 일반 파일 하나에 대해 원본과 대상이 담긴 일회용 확인을 거친다. 검색·스냅샷 변경은 확인을 무효화한다. 성공·취소·충돌·불확실한 이동 뒤 모두 양쪽 폴더를 다시 스캔한다. 스캔 실패 또는 폴더 교체 시 쓰기 신원을 폐기한다. 화면은 최소 720×720에서 분할하며 더 작아지면 오른쪽 상태를 보존하고 단일 보기로 전환한다.
- PNG는 8-bit 비인터레이스의 지원 색상 형식만 제한된 scanline/strip으로 처리한다. 지원하지 않는 프로필·투명도·애니메이션 의미를 조용히 버리지 않는다. 박스 축소는 저장된 샘플 공간의 정수 구간 평균이며 선형광·분수 면적 필터는 아니다. JPEG의 큰 입력은 지원되는 단일 scan과 디코더 축소 지원을 확인한다.
- 검증된 nearest 결과를 먼저 게시하고 box 결과를 별도 레이어로 표시한다. 줌·이동·크기 변경 기준점은 유지한다. 품질 변경 시 이전 채널 이미지를 해제하고 선택 품질에서 다시 만든다. 캐시는 최종 결과만 저장하며 접근 권한·경로·취소를 재검증한다.
- `FutureDelivery`, 썸네일 뷰포트 취소, RGBA 채널 메모리 절감, 압축 Blender 취소, bounded single-buffer read, 검색 좁히기 및 휴지통 관찰을 보존한다. `future_delivery.py`, `pdf_render_cache.py`와 archive 공용 엔진은 수정하지 않았다.
- Files ZIP 어댑터는 생성·새 폴더 추출·목록·CRC API를 제공한다. ZIP 탐색 화면은 기존 독립 압축 앱을 사용하며 Files에 중복 ZIP 대화상자를 추가하지 않는다.

## CI 담당자에게 필요한 연결

`test_qml.py`와 워크플로는 파일 소유권 때문에 수정하지 않았다. 기존 offline 단계는 `test_files*.py`를 자동 발견한다. Qt 단계에 같은 전체 패턴을 추가하면 `test_files_host_workflows.py`와 `test_files_preview_progressive_qt.py`도 건너뛰지 않고 실행된다.

```sh
"$RUNNER_TEMP/mallowkit-qt/bin/python" -B -m unittest discover -s apps/native/tests -p 'test_files*.py' -v
```

새 Qt 테스트는 속성 표시·닫기, 48px 터치 영역, 최소 분할 크기의 전송 확인, 양방향 전송, 필터 변경 시 승인 폐기, progressive 신호 전달과 품질·채널 전환을 검증한다. 새 테스트를 `test_qml.py`로 이동할 필요는 없다. 다만 기존 `QmlTests.test_files_split_search_sort_and_fresh_tab_reopen`의 복원 후 기대값은 #643 상태 복원 요구와 충돌하므로 담당자가 다음 다섯 검사를 갱신해야 한다. 기존 테스트를 수정하지 않은 실행에서는 이 항목의 실패를 숨기지 않는다.

```python
self.assertEqual(self.host.searchQuery, "match")
self.assertEqual(self.host.filterCategory, "document")
self.assertTrue(self.host.showHidden)
self.assertTrue(self.host.canBack)
# 검색 조건을 보존하므로 새 항목 검사는 원본 새 스캔에서 수행한다.
self.assertIn("fresh.txt", [row["name"] for row in self.host._tab.snapshot["rows"]])
```

`native-reference`의 기존 `test_board*.py` 발견은 그대로 사용한다.

Python 3.9는 `ast.parse(..., feature_version=(3, 9))`로 전체 native Python 문법을 검사한다. 실제 실행은 WSL Python 3.12/Qt offscreen이며 Python 3.9 런타임·실제 Wayland·실기기 검증과 구분한다.

## 변경 파일

총 33개 파일이며, 아래 경로 외의 다른 작업자 변경은 수정하거나 되돌리지 않았다.

- 수정한 Python 9개 (`apps/native/`): `files.py`, `files_copy.py`, `files_host.py`, `files_image_preview.py`, `files_move.py`, `files_preview.py`, `files_preview_cache.py`, `files_tabs.py`, `native_package.py`.
- 추가한 Python 4개 (`apps/native/`): `files_properties.py`, `files_zip.py`, `files_png_box.py`, `files_png_preview.py`.
- 수정한 QML 3개 (`apps/native/qml/`): `Files.qml`, `FilesPreviewDialog.qml`, `FilesSplitPane.qml`. 추가: `FilesPropertiesDialog.qml`.
- 수정한 테스트 3개 (`apps/native/tests/`): `test_files_move_boundary.py`, `test_files_tabs.py`, `test_files_transfer.py`.
- 추가한 테스트 9개 (`apps/native/tests/`): `test_files_host_workflows.py`, `test_files_package.py`, `test_files_png_preview.py`, `test_files_preview_metadata.py`, `test_files_preview_progressive_cache.py`, `test_files_preview_progressive_qt.py`, `test_files_properties.py`, `test_files_properties_scan.py`, `test_files_zip.py`.
- 수정한 문서: `apps/native/README.ko.md`, `docs/NATIVE-APPS.ko.md`. 추가한 문서: 현재 파일과 `docs/NATIVE-APP-INTEGRATION.ko.md`.

## 실행 검증

WSL 배포판 `Marshmallow`, 작업 경로 `/mnt/d/_Dev/Linux-Marshmallow`, Python 3.12.3, PySide6 6.12.1의 offscreen/software 환경에서 실행했다. Qt 가상환경은 `/home/dev/.venvs/marshmallow`이다. 추가 의존성은 프로젝트와 같은 Pillow 12.3.0, Mutagen 1.47.0, PDFium 5.8.0을 사용했다. 아래 표의 발견 명령은 모두 `python3 -B -m unittest discover -s apps/native/tests -p '패턴' -v`이며 Qt 가상환경의 Python을 사용한다.

| 패턴 / 검사 | 통과 | 실패 / 오류 / 건너뜀 |
| --- | --- | --- |
| `test_files*.py` | 460 | 0 / 0 / 0 |
| `test_native_package.py` | 12 | 0 / 0 / 0 |
| `test_board*.py` | 33 | 0 / 0 / 0 |
| 추가: `test_archive*.py` | 30 | 0 / 0 / 0 |
| 전체 native Python 3.9 문법 | 278파일 | 문법 오류 0 |

`app_runtime.py`와 해당 테스트는 최종 추가하지 않았으므로 조건부 런타임 검사는 해당 없음이다. 필수 테스트 합계는 505개이다. `git diff --check`와 새 문서 링크 검사도 통과했다. Files 종료 시 PySide6 Property 클래스만으로 재현되는 GC ResourceWarning 57개가 남는다. 테스트 직후 `gc.garbage`는 비어 있고 Python 모듈 종료 단계에서 발생했으며 필터로 숨기지 않았다.

추가 확장 검사 `test_qml.py -k files`의 최초 64개 실행은 61개 통과·3개 실패였다. 기존 단일 복사 호출 계약을 보존한 뒤 진행률/취소 2개를 재실행해 모두 통과했다. 남은 `test_files_split_search_sort_and_fresh_tab_reopen`은 위에 기록한 초기화 기대값 변경이 필요하다. 제안한 다섯 assertion만 메모리에서 바꾼 별도 1개 실행은 통과했으며, 원본 테스트 파일은 변경하지 않았다. 따라서 원본 QML 전체 통과로 보고하지 않는다.

추가로 모든 앱의 `test_qml.py`를 한 프로세스에서 실행했을 때 디스크 앱 테스트의 다른 스레드 타이머 종료 경고 이후 Files APK 테스트 진입 시 segmentation fault가 관찰되었다. 전체 실행은 미완료이며 원인은 확정하지 않았다. 파일 소유권 밖 테스트와 앱 코드를 수정하지 않고 관찰 결과를 인계한다.

## 독립 네이티브 앱 통합 차이 검토

HEAD `3d6fad2e`와 이전 누적 tip `70477c82`(#1062)를 비교했다. 현재 앱 카탈로그, 선택 앱의 선택 의존성 확인, 각 앱의 저장소와 종료 처리는 HEAD에 이미 통합되어 있다. 옛 `App.packages` 필드와 중복 패키지 맵을 되살리지 않는다. CLI의 기존 선택 앱별 의존성 검사를 유지하며, 사용처가 없는 `app_runtime.py`를 별도로 추가하지 않는다.

#1062의 `files_transfer.py`는 #868의 파일과 동일하다. 현재 `files_copy.py`·`files_move.py`가 더 강화된 게시·동기화·취소 계약을 제공하므로 공용 전송 엔진을 둘로 나누지 않는다. 분할 전송은 현재 엔진과 `FutureDelivery`에 연결하고 원본 부모 신원 및 양쪽 폴더 재검증을 결합한다.

압축은 현재 공유 archive 엔진을 사용한다. 별도 Files ZIP 구현과 기존 압축 앱이 다른 경로 검사·CRC·용량 제한을 갖지 않도록 `files_zip.py` 어댑터만 추가한다. 새 PNG·속성·ZIP 모듈과 속성 QML은 필수 번들 검사에 포함하고 `future_delivery.py`·`pdf_render_cache.py`의 기존 포함을 보존한다.

원본 tip의 누적 통합 문서는 당시 PR 순서와 미검증 상태를 설명한다. 현재 통합·검증 상태로 오인하지 않도록 그 상태 문구를 옮기지 않았다. 구체적인 고정 커밋·중복 비교 결정·CI 연결과 검증 경계는 [Files 통합 기록](FILE-PR-SYNTHESIS.ko.md)에 기록한다.
