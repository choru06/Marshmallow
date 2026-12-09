# 시작 compositor 설정의 원자적 no-replace 게시

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 기존 config.exists() 뒤 atomic_write(os.replace)는 검사와 게시 사이에 생성된 사용자 설정을 덮어쓸 수 있으며, dangling symlink도 exists()가 false라 교체합니다. 사용자 설정을 절대 덮어쓰지 않는다는 installer의 약속과 충돌합니다.

같은 디렉터리의 완성/fsync된 임시 파일을 hard-link로 원자적 no-replace 게시. EEXIST이면 기존 파일/링크/동시 생성자가 이기며, 모든 결과에서 임시 파일 정리. 지원하지 않는 filesystem/hardlink 권한은 기존 오류 메시지로 전달하고 안전하지 않은 replace fallback을 하지 않습니다. 설치된 바이너리/manifest의 업데이트 경로는 그대로. #1684/#1691과 별도 함수, 통합 시 세 경로 보존. 실제 concurrent process/파일시스템 검증 후속 기록.
