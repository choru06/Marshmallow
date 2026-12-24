# 잠금 화면과 창 전환기 통합

두 항목은 사용자가 시스템 설정에서 선택하는 리소스입니다. 설치 도구의 `UNITS`에 다음 디렉터리가 각각 한 단위로 등록되어 있습니다. 경로는 패키지의 `data/`를 기준으로 합니다.

| 리소스 | 패키지 ID | 추가할 설치 단위 |
| --- | --- | --- |
| KWin 창 전환기 | `org.marshmallow.switcher` | `kwin/tabbox/org.marshmallow.switcher` |
| Plasma 잠금 배경 | `org.marshmallow.lockscreen` | `plasma/wallpapers/org.marshmallow.lockscreen` |

## 잠그지 않고 밝은 배경과 코코아색 시계 적용하기

6.8.3의 밝은 배경 모습은 우유빛 원본, 공식 시계의 어두운 글자, 전용 배경 플러그인 세 가지로 구성됩니다. 이전 버전의 국소 음영은 배경 QML에 있던 방사형 그라데이션에서 나왔습니다.

배경의 설치 위치는 `$XDG_DATA_HOME/plasma/wallpapers/org.marshmallow.lockscreen/`이며 기본값은 `~/.local/share/plasma/wallpapers/org.marshmallow.lockscreen/`입니다. 배경 선택은 **시스템 설정 → 화면 잠금 → 모양 설정… → 배경 그림 종류 → 마시멜로 잠금 배경 → 적용**입니다.

아래는 **사용자가 밝은 배경을 선택할 때** 배포판 greeter의 보색 그룹을 지정하는 명령입니다. 대상은 `$XDG_CONFIG_HOME/kscreenlocker_greetrc`이며 기본값은 `~/.config/kscreenlocker_greetrc`입니다. 먼저 해당 파일의 기존 값 또는 파일이 없었다는 사실을 기록해 두세요. 세 키는 이 greeter가 표시하는 다른 배경에도 적용됩니다.

```sh
kwriteconfig6 --file kscreenlocker_greetrc --group Colors:Complementary --key ForegroundNormal 73,50,57
kwriteconfig6 --file kscreenlocker_greetrc --group Colors:Complementary --key BackgroundNormal 250,237,240
kwriteconfig6 --file kscreenlocker_greetrc --group Colors:Complementary --key ForegroundInactive 93,67,77
```

배경 선택을 저장하는 파일은 `$XDG_CONFIG_HOME/kscreenlockerrc`입니다. 선택 후 `[Greeter]`의 `WallpaperPlugin`이 `org.marshmallow.lockscreen`, 민트를 예로 들면 `[Greeter][Wallpaper][org.marshmallow.lockscreen][General]`의 `Palette`가 `Mint`입니다. 딸기우유는 기본값 `Strawberry`입니다.

새 greeter 프로세스가 설정을 읽습니다. 적용을 위해 현재 화면을 잠그거나 KDE를 재시작할 필요가 없습니다. 되돌릴 때에는 원래 키의 값을 복원하고, 새로 추가한 키만 같은 명령의 값 대신 `--delete`로 지우세요. 리소스 설치기는 이 설정 파일을 편집하지 않습니다.

## 창 전환기 갱신 확인

설치 경로는 `$XDG_DATA_HOME/kwin/tabbox/org.marshmallow.switcher/`입니다. 시스템 설정에서 선택하면 `kwinrc`의 `[TabBox]` 아래에 `LayoutName=org.marshmallow.switcher`가 저장됩니다. KWin 6.8.3은 한 번 연 전환기 객체를 레이아웃 이름별로 보관합니다. 같은 ID의 구버전을 이미 연 세션에서 예전 목록이 보이면, 설정의 미리보기 버튼은 새 프로세스로 설치 파일을 확인합니다. 다음 로그인 시 실제 Alt+Tab도 새 파일을 읽습니다. [KWin의 전환기 로딩 코드](https://github.com/KDE/kwin/blob/v6.8.3/src/tabbox/tabboxhandler.cpp)

기존 설치 기록의 경로와 순서를 보존하는 제거 시험과 중단된 트랜잭션 복구 시험을 통과했습니다. 두 항목은 설치 후 시스템 설정에서 사용자가 선택할 때 활성화됩니다.

통합 담당자께서는 배포 전에 두 패키지의 한국어 표시 이름과 설정 문구, 사용 안내를 **agy neon**으로 최종 검수해 주세요. 선택 방법과 검증 범위는 [사용 안내](SYSTEM-SURFACES.ko.md)에 있습니다.

실제 캡처는 `art/Lockscreen-Landscape.png`, `art/Lockscreen-Portrait.png`, `art/Lockscreen-Prompt.png`, `art/Window-Switcher-Landscape.png`, `art/Window-Switcher-Portrait.png`입니다. 배포본에 최종 QML과 캡처 5장, `tests/test_system_surfaces.py`, `tests/preview_window_switcher.py`를 함께 포함해 주세요.

| 최종 문구 검수 위치 | 화면에 나타나는 문구 |
| --- | --- |
| 잠금 설정 | 마시멜로 잠금 배경 · 팔레트 · 딸기우유 · 크림 · 라벤더 · 민트 |
| 창 전환기 설정 | 마시멜로 창 전환기 · 미리보기에서 전환할 창을 고르세요. |
| 창 목록 | 열린 창 · 제목 없는 창 · 최소화됨 · 열린 창이 없습니다. |
