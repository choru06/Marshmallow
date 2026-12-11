# 설치 파일 검증 누락 복구

기준 `cd6e95371edb592c25500a3e45a91b89a428ec21`. [실패 CI](https://github.com/choru06/Marshmallow/actions/runs/48476645726), job 148913731614의 `test_start_check_lists_every_runtime_file_in_the_shell`에서 시작 스크립트 필수 파일 목록 누락 확인. `ArtworkArrival.js`와 `RecentOpenLogic.js`는 실제 MediaArtwork.qml, RecentFilesCard.qml에서 import한다. `standalone/compositor_ipc.py`는 MIT 셸과 별도 compositor CLI 사이의 배포 helper다. 세 파일 모두 기존 common required 목록에 포함; optional/Plasma 경계 유지. 누락 시 런타임 진입 전 start.sh와 doctor가 실패를 표시한다. GPL 영역 수정 없음.

검증: 고정 Git tree 전체 (392 runtime paths, tree not truncated)와 doctor.required_files의 두 정규식에 동일한 파서를 적용해 목록 대조. 기존 필수 파일 3개 누락 → 0개, 420개 전체 목록 경로가 Git tree에 존재, 기존 optional 4개만 제외, standalone 목록에도 세 파일 존재. 실제 Python test_doctor.py 및 sh 실행은 full checkout 불가로 미실행. CI 확인 필요. 목록을 자동으로 모든 파일에서 생성하는 접근은 부분 설치의 누락을 검출하지 못해 제외.
