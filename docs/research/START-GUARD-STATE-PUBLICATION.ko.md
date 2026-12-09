# 세션 시작 보호 기록의 inode 기반 게시 경계
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 _save는 fsync 후 staging name을 os.replace하여 교체된 inode를 정상 state로 게시할 수 있었으며, child 실행 중 변경된 기록을 덮어쓸 수 있었다. 실제 filesystem fixture에서 fsync 직후 이름 교체를 주입해 baseline이 foreign 내용을 state.json으로 게시하는 것을 재현했다.

O_PATH pin 후 type/owner/mode/link count/size 검증, 검증된 inode만 읽기, 읽기 및 파싱 이후 stamp 재검증. run은 시작 시 관측한 state stamp를 종료 시 저장까지 전달. 첫 게시 시 pinned fd link로 atomic no-replace, 기존 기록 업데이트는 directory lock과 observed stamp 확인 후 rename, 게시 inode/metadata 검증 및 foreign staging 보존. 기존 boot/version/clock/lock/child 종료 정책 유지. 비협력 동일 UID writer에 대한 atomic compare-and-swap은 아니며 final check와 rename 사이의 외부 수정 가능성 및 directory 경로 교체는 별개 문제다. 실제 저장 충돌은 성공으로 보고하지 않는다.

로컬 CPython 3.13.5 실제 임시 filesystem, 추출한 함수로 6/6 통과(root), 일반 사용자 nobody로 6/6 재통과. staging swap, existing/initial appearance, hardlink/FIFO/symlink content open 거절, parse 동안 교체와 FD cleanup, initial publication race, 일반 저장/갱신 및 boot 변경 검증. 기존 test_session_start_guard_boot.py direct helper 호출 갱신, 신규 tests 6개. full checkout/CI 미실행; 기존 #1429 child wait PR과 분리.

재현: python3 -B tests/test_session_start_guard_boot.py
