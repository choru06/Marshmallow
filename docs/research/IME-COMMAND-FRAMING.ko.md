# IME 명령 스트림: 프레임 경계와 과대 레코드 복구

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 read_input의 누적 8192바이트 검사 후 buffer.clear()는 긴 레코드의 남은 suffix를 새 JSON 명령처럼 해석할 수 있고, 같은 read에 들어온 정상 레코드도 버립니다. 실제 stdin은 부모 전용이며 외부 권한 확대 문제로 과장하지 않습니다. 후보 선택/페이지 이동은 이미 revision/owner를 검증하므로 이를 유지합니다.

LF 프레이밍의 레코드별 한도, overflow discard-until-LF, 다음 정상 레코드부터 복구. 4096-byte read와 8192-byte 레코드 한도 유지, recursion error도 malformed JSON으로 폐기. 기존 소유권 검증과 1회 consume 보존. 새 의존성/타이머 없음.

테스트: 6 길이 × 5 chunk 분할의 동일 프레이밍, 과대 레코드 suffix 및 정상 다음 레코드, CR/LF 경계. 로컬 실제 Python 검증 결과는 별도 기록. 실제 Fcitx/Wayland 입력기 미검증.
