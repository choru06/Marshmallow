# Mallow Compat Phase 0.8 — DXVK / VKD3D-Proton 그래픽 라이브러리 검사

## 사용자 흐름

이미 신뢰하는 출처에서 얻어 직접 압축 해제한 릴리스와 기존 Wine prefix를 사용한다. 다운로드/압축 해제/실행/설치/삭제/레지스트리 변경은 하지 않는다. 독립 모듈 CLI를 유지하며 Phase 1 통합 후보에서는 동일한 인수를 `python3 -B -m apps.compat graphics`로도 전달할 수 있다.

    python3 -B -m apps.compat.graphics source dxvk --arch x86_64 --source /path/to/dxvk-release
    python3 -B -m apps.compat.graphics prefix dxvk --arch x86_64 --prefix /path/to/prefix --layout wow64
    python3 -B -m apps.compat.graphics compare dxvk --arch x86_64 --source /path/to/dxvk-release --prefix /path/to/prefix --layout wow64
    python3 -B -m apps.compat.graphics plan dxvk --arch x86_64 --source /path/to/dxvk-release --prefix /path/to/prefix --layout wow64
    python3 -B -m apps.compat.graphics compare vkd3d-proton --arch x86 --source /path/to/vkd3d-release --prefix /path/to/prefix --layout wow64

## 지원 범위

| 제품 | 릴리스 디렉터리 | DLL |
| --- | --- | --- |
| DXVK | x32 / x64 | d3d8(선택), d3d9, d3d10core, d3d11, dxgi |
| VKD3D-Proton | x86 / x64 | d3d12, d3d12core |

사용자가 선언한 레이아웃에 따라 win32의 x86은 system32, wow64의 x86은 syswow64, x86_64는 system32. 이 값은 prefix ABI 자동 판정이 아니다. x86/x86_64 PE DLL의 최소 DOS/COFF/optional header/section table 구조 및 DLL flag를 검증한다. ARM/ARM64EC 등은 지원하지 않는다. 파일의 SHA-256을 선택한 아키텍처에서만 스트리밍 계산한다. 버전/서명/실제 로드 가능성/신뢰를 추론하지 않는다. 원본 릴리스의 출처·서명은 별도 확인해야 한다. 동일 바이트는 지정된 참조와의 일치만 뜻한다.

DXVK는 Direct3D 8~11 그래픽 변환 후보, VKD3D-Proton은 Direct3D 12 후보이다. VKD3D-Proton의 DXGI 연계는 별도이며 target dxgi.dll의 구조 힌트만 추가 표시한다. 호환 DXVK DXGI가 실제 설치 또는 사용 중이라는 결론은 내리지 않는다.

## 안전 및 자원 계약

- 지정 경로만 열고 알려진 파일 이름만 조사. 경로 하위 구성 요소의 symlink를 따라가지 않고 FIFO/특수 파일을 읽지 않는다. DLL 이름은 대소문자 무시로 찾되 둘 이상이면 충돌로 표시한다. Wine이 기본 제공하는 외부 링크는 미확인으로 표시하며 변경하지 않는다.
- 최대 디렉터리 8192항목, DLL당 64 MiB, 256 KiB 스트리밍 청크, 제한된 PE offset. 한 번의 요청에서 한 계층/한 아키텍처만 읽는다. 전체 파일을 메모리에 올리거나 백그라운드 스캔을 시작하지 않는다. 파일 I/O 자체의 시간은 제한하지 않으며 원격/정체 파일시스템에서는 지연될 수 있다.
- descriptor-relative open, 일반 파일 검증, fstat/경로 비교, 읽기 전후 identity/mtime/ctime 재검증. 폴더가 바뀌면 전체 조회 거부. 파일의 동시 변경이 감지되면 hash를 폐기한다. 파일 시스템 전체에 대한 원자적 스냅샷은 아니다.
- prefix는 현재 uid의 비공유 쓰기 폴더, 협력 관리 호출과 nonblocking exclusive flock 사용. 외부 Wine/도구 및 이미 분리된 서버의 유휴 여부는 확인되지 않는다. 비교 결과는 서로 별도의 읽기 시점이다. 안전한 설치/백업 가능 여부는 false. 
- 기존 DLL과 동일/상이/누락/미확인, 원본 미확인, 대소문자 충돌 등을 구분한다. 새 설치 계획 UI의 읽기 전용 사전 증거로 사용한다. 덮어쓰기/교체/백업/복원, DLL override 변경, 자동 실행/fallback은 후속 작업이다.

## 읽기 전용 설치 계획

plan은 compare 결과에 파일별 preserve/candidate-copy-missing/blocked-replacement-needs-backup/blocked-target-unknown/blocked-source-unknown/skip-optional-absent 및 추가 후보 복사 바이트 수를 덧붙인다. 기존 파일과 동일한 경우에도 실제 활성 렌더러는 미확인이다. VKD3D-Proton은 호환 DXGI 의존성을 증명할 수 없어 항상 blocked. 차단 항목이 없고 대상에 없는 파일만 있는 경우 review-required이며, 설치 가능하다는 뜻이 아니다. approval=not-granted, execution_supported=false, safe_to_install=false를 항상 반환. 실행 명령을 생성하거나 파일을 쓰지 않는다.

## 검증 및 후속

단위 테스트는 합성 PE header fixture, 임시 파일, 실제 flock, 링크/FIFO, 파일/폴더 변경, byte hash 및 CLI JSON을 사용한다. 실제 DLL 코드/릴리스 버전/게임 실행/Vulkan driver capability/전력은 별도 검증 필요. 안전한 offline snapshot 및 복원 계약을 먼저 구현한 뒤 명시적으로 승인된 설치 트랜잭션을 추가한다.

Upstream:
- https://github.com/doitsujin/dxvk/blob/master/README.md
- https://github.com/HansKristian-Work/vkd3d-proton/blob/master/README.md
- https://github.com/HansKristian-Work/vkd3d-proton/blob/master/setup_vkd3d_proton.sh
