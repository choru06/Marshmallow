# 일반 화면 캡처의 완성 파일 게시 경계

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 기존 grim/Spectacle 호출은 공개 marshmallow-*.png 이름을 먼저 예약해 빈 파일이나 부분 PNG가 파일 관리자/다른 소비자에 노출됩니다. 실패 cleanup도 경로로 이루어져 저장 폴더가 교체되면 다른 파일을 제거할 수 있습니다. portal 경로에는 별도 원자적 publication이 이미 있지만 일반 캡처는 누락되었습니다.

일반 캡처도 0700 private staging directory + tool 전용 capture.png를 사용합니다. 열린 stage/destination dirfd에 고정해 검증, mode 0600, file fsync 이후 검증된 inode를 no-replace hardlink로 공개. 기존 이름 충돌 시 기존 파일 유지. cleanup은 stage의 알려진 basename 및 일치하는 directory만 대상으로 하며, 공개된 파일은 실패 시에도 제거하지 않습니다. 기존 Spectacle의 inode 교체 허용, grim/slurp 옵션, 사용자 취소, 반환 path/filename 계약 유지. 같은 UID의 악의적 동시 조작에 대한 완전한 원자적 compare-and-swap이나 완전한 crash durability를 주장하지 않습니다.

회귀: 공개 파일 노출 없음, 기존 파일 충돌, folder replacement, 기존 실패/취소 및 hardlink 검증. 로컬 Python 검증 결과 후속 기록. 실제 Spectacle/grim UI, 비표준 filesystem 및 권한 환경 미검증.

추가 리뷰: chmod 이전 path/FD의 전체 signature 재검증 및 selector 완료 직후 취소 검사를 추가했습니다. 실제 파일시스템/하드링크를 사용한 3개 초기 신규 회귀는 로컬 Python 통과, 후속 2개도 별도 실행 기록 예정.
