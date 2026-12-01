# 잠금 화면과 창 전환기 통합

두 항목은 사용자가 시스템 설정에서 선택하는 리소스입니다. 설치 도구의 `UNITS`에는 다음 디렉터리를 각각 한 단위로 등록해 주세요. 경로는 패키지의 `data/`를 기준으로 합니다.

| 리소스 | 패키지 ID | 추가할 설치 단위 |
| --- | --- | --- |
| KWin 창 전환기 | `org.marshmallow.switcher` | `kwin/tabbox/org.marshmallow.switcher` |
| Plasma 잠금 배경 | `org.marshmallow.lockscreen` | `plasma/wallpapers/org.marshmallow.lockscreen` |

기존 설치 기록의 경로와 순서는 보존해 주세요. 두 항목의 활성화는 시스템 설정에서 사용자가 선택할 때 이루어집니다. 전역 테마 기본값이나 설치 후크에 잠금 배경·창 전환기 선택을 추가할 필요가 없습니다.

통합 담당자께서는 배포 전에 두 패키지의 한국어 표시 이름과 설정 문구, 사용 안내를 **agy neon**으로 최종 검수해 주세요. 적용 방법과 격리 세션에서 확인한 범위는 `docs/SYSTEM-SURFACES.ko.md`에 기록합니다.
