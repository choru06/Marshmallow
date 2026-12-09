# Files: 단어 조합 검색

기준 main: `a71d92b0f9588771014f91f1316386182dcb86b1`. 폴더의 현재 스냅샷에서 이름을 찾는 작업에 한정한다. 전체 OS 검색 또는 본문 인덱싱의 대체가 아니다.

## 비교와 선택

| 환경 | 확인한 실제 기능(공식 문서) | 적용/한계 |
|---|---|---|
| [Windows](https://support.microsoft.com/en-us/windows/experience/performance-optimization/search-indexing-in-windows) | 파일 이름·속성·본문 인덱스, Classic/Enhanced | 즉각적인 이름 필터를 우선. 전역 인덱싱은 별도 작업 |
| [macOS](https://support.apple.com/en-lb/guide/mac-help/-mh15155/mac) | Finder 조건 조합·키워드 | 조건 조합을 별도 대화상자 없이 입력 |
| [iPadOS](https://support.apple.com/en-ie/guide/ipad/ipadb3b759ed/ipados) | 이름·유형·위치/태그 범위 | 현재 폴더라는 범위 유지, 기존 터치 입력 재사용 |
| [Android](https://support.google.com/files/answer/9765316?hl=en) | 이름·유형·날짜 및 지원 기기의 Smart Search | 별도 AI/본문 스캔 없이 이름 단서 결합 |
| [One UI](https://community.samsung.com/my/conversations/tips-howto/how-to-find-and-manage-files-on-your-samsung-galaxy-device/r1_38158980) | My Files 이름 검색 및 유형 분류 | 기존 3D/이미지/문서 필터와 함께 동작 |
| [GNOME](https://help.gnome.org/gnome-help/files-search.html) | 여러 이름 단어와 필터 | 단어 순서와 구분자에 독립적인 일치 |
| [KDE](https://docs.kde.org/stable_kf6/en/dolphin/dolphin/quick-tips.html) | 현재 보기 필터·이름/본문 검색 | 가벼운 현재 보기 필터를 유지 |
| [COSMIC](https://system76.com/cosmic/apps) | type-to-search, 경로 자동완성 | 입력마다 동기 갱신하되 스냅샷 인덱스 재사용 |

문서상 비교이며 동일 하드웨어에서 경쟁 제품을 구동하거나 속도를 비교한 것이 아니다. 다른 영역의 열려 있는 PR과 겹치지 않게 파일 이름 필터를 선정했다.

## 계약

- 공백으로 분리된 모든 단어가 NFC/casefold 파일 이름에 포함되어야 한다. 순서·중복 무관. 한 글자 검색 및 기존 정렬, 숨김, 유형은 그대로 유지. 공백만 입력하면 이름 필터를 해제한다.
- 전체 검색어를 큰따옴표로 묶으면 내부 문구를 연속 문자열로 찾는다. 예: `"scene café"`. 닫히지 않은 따옴표는 문자 자체로 처리한다. 복합 구문/부분 인용/이스케이프 언어는 제공하지 않는다. 실제 따옴표가 포함된 이름은 외부 따옴표로 다시 묶어 검색할 수 있다.
- 예: `한글 CAFÉ` → `Café_한글_scene.blend`, `scene Café 한글.fbx`. 기존 검색은 두 단어가 연속되고 순서가 맞아야 했다.
- 양쪽 패널이 동일 BrowserTab을 사용하며 접근성 설명을 제공한다. UI의 기존 IME, 탭, 정렬, 선택·작업 승인 갱신을 유지한다.
- 캐시 재사용은 모든 이전 단어가 새 단어 하나에 포함됨이 증명될 때만 허용. 문구→단어 전환, 삭제, 조합 변화, 필터/정렬/스냅샷 변경은 필요한 경우 전체 후보에서 재평가한다. 디스크 추가 읽기, 영구 인덱스, 새로운 권한 없음.

## 검증

실제 원격 소스의 검색 관련 부분을 로컬 Python 모듈로 재구성하고 FNV-1a 비교(기준 files d590660b, BrowserTab 8f3f30a0; 후보 00481951, 40a4c57a). 전체 clone은 DNS 실패. CPython 3.13.5에서 신규 5개 테스트 RED 5/5 실패 → GREEN 5/5 통과. 기존 literal 검색 계약 테스트는 명시적 따옴표 검색을 검증하도록 갱신했다. 캐시 사용/미사용 결과 1800회 비교(3 정렬×2 숨김×3 유형×100 전환) 일치.

5000개 합성 파일명(50개당 한 개 혼합 Unicode 프로젝트 파일), 각 101 표본, 5 warmup, 캐시 준비 후 쿼리 시퀀스 총 시간 ms p50/p95:

| 시퀀스 | 기존 | 후보 | 후보 강제 전체 재평가 |
|---|---:|---:|---:|
| 단일 단어 점진 입력(6회) | 0.055/0.072 | 0.066/0.104 | 2.178/2.516 |
| 단어 조합(4회) | 0.356/0.394 | 0.090/0.110 | 1.501/1.616 |

두 번째 시나리오의 기존 결과는 검색 의미가 달라 성능만 직접 비교할 수 없다. 단일 단어의 소폭 지연 증가도 공개한다. 실제 Qt 프레임/입력 지연, 대량 파일의 디스크 I/O, 메모리 및 실기기 경쟁 OS 비교 결과가 아니다.

전체 CI: `python3 -B -m unittest discover -s apps/native/tests -p 'test_files*.py' -v`. 실제 Qt에서 좌/우 패널, IME 조합, 정렬 변경, 탭 전환, 빈 결과/리셋 및 복사·이동 승인 재검증 필요. Draft 상태로 제출한다.

## 후속 격차

본문/메타데이터 색인, 하위 폴더 검색 범위, 검색 결과별 일치 근거, 저장된 검색 및 중단/오류 복구는 별도 수명·권한 설계 및 실제 사용자 실험이 필요하다. 이 변경으로 전체 경쟁 OS 우위를 달성했다고 주장하지 않는다.

## Wave 5B 통합 검증 (2026-12-09)
공유 suffix/path 스캔 hint 최적화와 결합했으며, WSL의 실제 Qt 6.12.1 환경에서 test_files*.py 486개가 모두 통과했다. 신규 단어/문구 검색 5개와 기존 hidden/category/order, Unicode 정규화, 스냅샷·승인 무효화 검사를 보존했다. Python 3.9 문법을 확인했다. 실제 Wayland·물리 기기 검증은 수행하지 않았다.
