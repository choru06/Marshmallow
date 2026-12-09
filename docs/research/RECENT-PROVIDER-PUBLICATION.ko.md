# 최근 파일 권한 관측의 게시 경계
기준 main 8c1df618aee53ad01af8330087ff28e29db6db86. read_bookmarks는 XML 파싱 직후 provider inode를 재검사하지만, 그 후 목록 순위 계산·대상 lstat/access 중 기록 변경/삭제/비공개 전환이 가능했다. 새 공통 snapshot은 실제로 읽고 검증한 provider signature를 전달하고, 목록/검색은 bounded 결과 수집 직후, 선택 동작은 실제 선택 행이 생성된 직후 한 번 더 확인한다. 마지막 검사는 외부 provider 변경과 IPC dispatch를 원자적으로 묶는 락은 아니다. #1298은 긴 미리보기 렌더 이후 검사를 별도로 추가하고 있으며, 이 PR은 그 이전의 공통 관측 및 목록/검색/속성/선택 경계를 보완한다.

로컬 Linux의 main/candidate 동일 함수 추출본에서 실제 임시 XBEL/파일로 3 tests 실행. rewrite/atomic replace/remove × 7 동작=21개 baseline 실패, candidate 3 tests 전체 통과. 1000개 파일/21쌍 warm 파일시스템 A/B: 목록 10.356→10.215 ms, 20번째 선택 10.325→10.272 ms, 검색 11.189→11.289 ms(중앙값, 차이는 측정 변동 범위로 성능 개선 주장 없음). Path.lstat 호출은 provider 1→2, 대상 20→20으로 제한. 기존 파일/검색 결과 동등성 확인. 파일 매니저 호출 자체는 mock으로 검사했다.

```sh
python3 -B tests/test_recent_files.py
git show 8c1df618aee53ad01af8330087ff28e29db6db86:companion-shell/recent_files.py > /tmp/mm-recent-baseline.py
python3 -B tests/benchmark_recent_publication.py --baseline /tmp/mm-recent-baseline.py --candidate companion-shell/recent_files.py
```
전체 저장소 CI와 실제 Wayland/파일 매니저 IPC, #1298 병합 뒤 렌더 경계 통합은 미검증.
