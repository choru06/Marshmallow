# Mallow Compat Phase 0.6 — 앱별 Wine 호환성 레시피

2026-12-07 · #452 후속

## 사용

기존 앱을 등록한 뒤 현재 리비전과 레시피를 조회한다.

    python3 -B -m apps.compat catalog recipe APP_ID
    python3 -B -m apps.compat catalog configure APP_ID --revision CURRENT_REVISION --graphics native-first --hud fps --dxvk-fps 40
    python3 -B -m apps.compat catalog plan APP_ID
    python3 -B -m apps.compat catalog run APP_ID

configure는 전체 설정 교체다. 생략한 옵션은 default/0으로 돌아간다. 새 리비전을 조회한 뒤 옵션 없이 configure하면 기본 레시피로 돌아간다. 변경 없는 경우 파일을 다시 쓰지 않는다. 실행은 별도 명시적 run만 수행한다. 기존 외부 및 관리 prefix의 Wine EXE 등록에 적용하며 MSI/APK/Steam/Flatpak 등에는 적용하지 않는다.

| 옵션 | 허용 값 | 효과 |
| --- | --- | --- |
| graphics | default / builtin / native-first | d3d9,d3d10core,d3d11,dxgi의 Wine DLL load order만 지정; native-first는 n,b; builtin은 b |
| debug | default / quiet / dll-load | WINEDEBUG -all 또는 +loaddll |
| hud | default / fps / device-fps | DXVK_HUD fps 또는 devinfo,fps |
| dxvk-fps | 0 또는 15~240 정수 | DXVK_CONFIG의 dxvk.maxFrameRate = n을 지정; 0은 이 레시피가 설정하지 않음 |

default는 해당 키를 레시피가 덮어쓰지 않는다는 뜻으로, 외부 상속 설정 및 prefix/앱의 기존 설정을 제거하지 않는다. 관리 prefix의 기존 WINEARCH/loader/server/DLL 환경 정리는 유지한다. 명시적인 그래픽 옵션은 기존 WINEDLLOVERRIDES 전체를, FPS 옵션은 상속된 DXVK_CONFIG 전체를 교체한다. 다른 설정과 병합하지 않으며 실행 자식 환경에만 적용한다. 다른 앱이나 부모 환경·레지스트리·파일은 수정하지 않는다. 사용자에게 plan의 환경 변수를 미리 보여 주고 적용은 명시적 선택으로 제한한다.

native-first는 이미 설치된 네이티브 DLL을 먼저 시도한다. DXVK/VKD3D를 설치하거나 WineD3D/DXVK 실제 선택을 확인하지 않는다. DLL 설정은 앱을 실패하게 할 수 있다. HUD와 FPS 제한은 DXVK가 실제로 사용되고 해당 옵션을 지원하는 버전일 때만 효과가 있으며 D3D12/VKD3D/기타 렌더러에 적용된다고 보장하지 않는다. upstream에서 DXVK_FRAME_RATE는 제거되었으므로 사용하지 않는다. 현재 dxvk.maxFrameRate 설정을 DXVK_CONFIG로 전달한다. 외부 limiter가 있다면 중복 제한을 피하고 하나만 사용한다. 실제 프레임 페이싱/전력 절감 및 구버전 호환은 별도 검증이다.

## 보존 및 승인 계약

기존 catalog v1 레코드를 그대로 읽으며 조회/기본 no-op은 migration하지 않는다. 변경 시 v2 (recipe/revision 추가)로 atomic replace. UUID revision으로 stale edit 거절; v1의 최초 리비전은 기존 앱 ID. 등록 target/prefix/file identity 보존, 파일 변경을 승인한 것으로 취급하지 않는다. 등록 ID/이름도 유지. v2에서 기본 설정으로 되돌려도 v2 형식 유지. 구버전 마시멜로의 v1-only parser는 v2를 읽지 못하므로 downgrade 시 별도 migration이 필요하다.

현재 uid 전용 기존 등록 디렉터리, 0600 임시 파일, fsync, descriptor-relative os.replace 및 디렉터리 fsync. 협력 configure/remove는 directory flock으로 조율, nonblocking. 기존 add는 UUID no-overwrite publish이므로 기존 ID를 변경하지 않는다. JSON duplicate keys를 거절. 구성 조회나 plan은 읽기 전용, 실행 계획에는 catalog file identity를 추가하여 계획 후 레시피 변경/등록 해제 시 실행 전 재검증한다. 동일 uid 공격, 완전한 TOCTOU 방어 및 다운그레이드 호환을 보장하지 않는다. 레시피는 임의 shell/argv/env, DLL 경로, 외부 코드, 라이브러리 자동 설치를 허용하지 않는다.

## 자원 및 남은 작업

상주 데몬, polling, 자동 전원 변경, 다운로드/설치, 시스템 설정 수정 없음. Wine 버전 선택 및 Wine/wineboot/wineserver 세트 검증, DXVK/VKD3D 설치 검증, 실제 GPU/프레임/전력 측정, 스냅샷 백업 및 GUI 연결은 별도. 단위 테스트는 임시 catalog/파일 및 mock 실행을 이용하며 실제 Wine/게임/3D 앱 실행을 검증하지 않는다.

참조: https://man.archlinux.org/man/wine.1.en ; https://github.com/doitsujin/dxvk ; https://github.com/doitsujin/dxvk/releases ; https://github.com/doitsujin/dxvk/blob/master/dxvk.conf
