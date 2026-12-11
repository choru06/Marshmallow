# 음악 재생 경로 검증 일원화

## 근본 원인

`inspect_track` 및 `MusicLibrary.add`는 절대 경로와 허용 확장자를 확인하지만 `MusicLibrary.source`는 저장된 경로의 fingerprint만 검사합니다. 손상된 DB 레코드의 상대 경로 및 지원하지 않는 확장자가 현재 파일과 일치하면 재생 승인이 반환됩니다. 저장 DB를 신뢰 경계로 간주하지 않고 실제 재생 직전에 가져오기와 동일한 경로 계약을 검사합니다.

## 변경

- 세 호출 지점에 공통 `_track_path`를 적용합니다. 기존 정규 파일/크기/fingerprint/저장소 생명주기 검사는 그대로 유지합니다.
- DB 스키마, 유효한 음악 파일, 대소문자 확장자, 과거 4필드 fingerprint 및 선택적 artwork의 동작은 유지합니다. 새 의존성 또는 외부 코드 없음.

## 검증

기준 main cd6e95371edb592c25500a3e45a91b89a428ec21, music_core.py blob c730cb557527aca2ad8920207683671084938ec4. 전체 clone/raw DNS 실패로 원본의 `source`, `_validate_observation`/`fingerprint`, SQL projection을 그대로 추출해 FNV-1a (UTF-16) `3629e900`, `ff26ecec`, `eceea61d` 확인. 실제 Python 3.13.5 SQLite 및 임시 정규 파일/심볼릭 링크를 사용하는 격리 테스트 8개(저장소 check만 mock): 기준 6 PASS/2 FAIL(상대경로, 미지원 확장자), 수정 8 PASS/0 FAIL. 기존 정규 절대 경로, legacy fingerprint, 변경 파일, symlink, 없는 ID, oversized artwork 및 import 검증을 포함합니다. 기존 `test_music_metadata_bounds.py`에 실제 MusicLibrary 통합 회귀를 추가했습니다. 해당 전체 파일, Qt, 실제 재생, 전체 CI는 이 환경에서 미실행입니다. Draft.
