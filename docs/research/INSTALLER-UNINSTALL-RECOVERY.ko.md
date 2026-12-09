# 컴포지터 설치 제거의 대상 권한과 복구 보존

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 기존 uninstall은 manifest가 prefix 안이면 임의 파일도 삭제할 수 있었고, 일부 unlink 실패에도 manifest를 제거하고 성공을 반환했습니다. 새 installer는 정확히 네 파일만 생성하므로 실제 생성 집합을 삭제 허용 집합으로 사용합니다.

작은 regular manifest를 no-follow/nonblocking FD로 읽고 실제 prefix, 정확한 네 경로, 중복/외부 경로를 선검증. root/share/bin을 directory FD로 고정하고 symlink directory를 거부, lstat inode/type 확인 후 descriptor-relative unlink. 일부 실패 시 기존 manifest를 보존하고 비정상 종료, 이미 없는 파일은 retry에서 허용. 해당 이름의 파일 소유권을 암호학적으로 증명하지 않으며, 동시 악성 rename/unlink의 완전한 원자성을 보장하지 않음. prefix 내부 symlink 디렉터리 설치는 안전상 자동 제거 거부. 사용자 config와 직접 설치한 로그인 매니저 entry는 기존처럼 보존.

Python regression: unrelated prefix path, symlink parent, partial unlink + retry, FIFO/symlink manifest. 로컬 실제 Python 검증은 후속 기록. #1684 launcher 경로 변경과 독립(같은 파일 다른 함수).
