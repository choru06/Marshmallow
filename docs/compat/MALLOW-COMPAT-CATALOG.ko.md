# Mallow Compat Phase 0.2 — 실행 파일 검사와 로컬 앱 등록

2026-12-04 · #18 후속 개발

## 근거와 범위

#17의 [Phase 0 소스 리뷰](https://github.com/choru06/Marshmallow/blob/d5f2ed8598e759e3da6c53e44d4713b47376952e/docs/research/MALLOW-COMPAT-PHASE0-REVIEW.ko.md)의 COMPAT-R01/R03/R05/R06, COMPAT-T02를 구현한다. #10/#13 Launcher/doctor 및 #16 MallowKit UI에 손대지 않는다. 실행 계층에 독립적인 읽기 전용 inspector 및 명시적 등록 API를 추가하며 별도 daemon, 자동 scanning, polling, 다운로드, 설치, 권한 승격은 없다.

## 형식/아키텍처 검사

PE의 MZ/e_lfanew/PE signature/COFF machine, ELF class/byte order/machine와 AI marker, CFB signature, APK 후보 ZIP central directory의 AndroidManifest.xml 이름 및 lib/<ABI>/*.so를 확인한다. DOS MZ만 있는 파일은 Windows로 단정하지 않는다. ZIP 표준 단일 디스크 central directory의 최대 4 MiB, 10000 entries만 확인하고 ZIP64/비표준/한도 초과는 unknown. EOCD의 제한된 범위를 별도로 읽어 최대 4 MiB central directory를 자체 파싱하며 archive 객체로 다시 읽지 않는다. 내용을 풀거나 manifest를 해석하지 않는다. 16 MiB 이내의 PE 헤더만 검사하며 나머지는 unknown. 다른 CPU 아키텍처는 변환 필요 가능성을 표시할 뿐, Box64/FEX 설치 여부나 실행 가능성은 판단하지 않는다. APK ABI는 포함된 네이티브 라이브러리의 이름 힌트이며 Java-only/분할 APK/GMS/DRM/서명 검증이 아니다.

이 명령은 진단 조언이다. 기존 plan의 확장자 기반 routing을 바꾸지 않으며, 신뢰하지 않는 파일을 실행해도 안전하다는 뜻이 아니다. 향후 UI는 검사 결과를 보여 주고 불명확한 형식에 대해 확인을 받아야 한다.

## 실행 전 identity 재검증

계획 생성 시 실제 engine binary 및 파일 경로의 resolved path, device/inode, uid/mode, size/mtime_ns/ctime_ns, Wine prefix directory의 identity/mode를 기록한다. 실행 직전 동일한지 검사한다. 정상적인 prefix 내부 데이터 변경은 directory mtime을 비교하지 않아 허용하지만 폴더 교체/권한 변화는 거절한다. 감지할 수 없는 변경 또는 identity 미확인은 실행 거절. 조회용 plan은 명령 탐지 race에서 incomplete일 수 있다.

이 비교는 신뢰된 로컬 경로의 실수/일반적인 교체 탐지이며 cryptographic digest, signer, 완전한 TOCTOU 방어, 동일 사용자 공격 방어, Wine/Waydroid의 경로 재오픈 보호를 보장하지 않는다. engine wrapper가 다른 바이너리를 호출하는 경우와 설치된 패키지 ID/버전 변경은 별도 gate다. Wine prefix 기존 쓰기 권한 검사는 유지되며 0755는 타 사용자의 읽기 가능성이 있어 private 0700이나 sandbox와 다르다. prefix 생성/이전은 이후 명시적 승인 기능으로 남긴다.

## 등록 계약

XDG_DATA_HOME/marshmallow-compat-apps (기본 ~/.local/share) 전용 폴더, 0700; 각 immutable v1 JSON 0600, opaque UUID. 파일 이름이 아니라 UUID로 이름 중복을 허용한다. 등록 시 실행 명령/환경 변수는 저장하지 않고 검증한 engine·target·prefix·파일 및 prefix identity만 기록한다. 설치 작업(MSI/APK)은 등록하지 않는다. 등록할 때 엔진 명령이 있어야 하지만 목록 조회 시 시작하지 않는다. Wine EXE가 실제 설치 프로그램인지 판별하지는 못한다. 실행 파일 또는 Wine prefix 디렉터리 교체·권한 변경 시 다시 등록해야 하며 앱 업데이트 이후에도 같은 규칙을 적용한다.

파일은 O_NOFOLLOW/O_NONBLOCK, 열린 fd owner/mode/type/nlink/size 검사, 32 KiB 상한. atomic hardlink publish(no overwrite), 파일 및 디렉터리 fsync. 손상되거나 링크인 레코드는 목록의 invalid_count에 표시하고 자동 삭제하지 않는다. 삭제는 해당 등록만 지우며 prefix, 원본 앱, 저장 파일을 지우지 않는다. 기존 사용자의 앱 카탈로그/desktop entry는 건드리지 않는다. 등록 폴더 항목 수 제한은 정상 동시 등록의 hard quota가 아니며 다수 외부 writer 및 같은 uid 공격에 대한 보안 격리가 아니다.

## 남은 개발

- COMPAT-T03: [Phase 0.3](MALLOW-COMPAT-INVENTORY.ko.md)에서 Flatpak user/default system + arch/branch exact ref 및 Waydroid status를 추가했다. Steam 설치 위치와 manifest, Waydroid 실제 readiness 및 package inventory, 기타 system installation은 남는다. 설치·실행이 분리된 실제 상태 조회/명시적 runtime 준비.
- 앱별 runtime version/recipe, prefix 생성 및 백업/복원, launcher/MallowKit UI와 MIME chooser. 레코드 갱신은 revision/CAS, UI 승인에는 fingerprint 재확인과 일회 token.
- 앱이 준비됐다는 실제 신호 및 process ownership, cgroup/PSI/GPU/전력 관찰. 이미 시작된 공유 서비스를 무단 정지하지 않는다.
- 실제 Windows/Android/ARM/Steam/Flatpak/Wayland/IME/3D 앱 테스트. 이번에는 synthetic header/ZIP, 모의 실행 및 XDG 임시 파일 테스트만 수행.

공개 계약: https://learn.microsoft.com/en-us/windows/win32/debug/pe-format · https://docs.appimage.org/reference/specification.html · https://developer.android.com/ndk/guides/abis · https://docs.flatpak.org/en/latest/flatpak-command-reference.html

## Phase 0.6 레시피 확장

기존 immutable v1 레코드 읽기를 유지하며 명시적인 설정 변경만 v2로 원자적으로 교체한다. revision 비교 및 협력 writer 잠금, 실행 계획의 레코드 identity 검증을 추가한다. [Wine 레시피 계약](MALLOW-COMPAT-RECIPES.ko.md)을 참조한다.

## Phase 0.7 실행 엔진 확장

Java JAR, .NET 앱 DLL, Mono EXE, Python/Node.js 스크립트, DOSBox 파일 및 Box64 ELF를 기존 파일 identity 등록 대상으로 추가한다. ScummVM은 exact target 문자열로 등록하며 엔진 명령 탐지 및 실행 시 재검증을 따른다. 기존 Wine/설치 경계 및 v1/v2 레코드 형식은 바꾸지 않는다. [확장 실행 엔진과 routes 계약](../MALLOW-COMPAT.ko.md#실행-엔진-확장과-파일별-경로-조회-phase-07) 참조.

## Phase 0.8 환경별 등록

FEX/QEMU user-mode 파일은 기존 파일 identity 대상이다. Bottles/Bottles Flatpak/Distrobox는 환경과 프로그램을 묶은 `환경/프로그램` selector를 저장하고 plan 시 재검증한다. 동일한 프로그램 이름을 다른 환경에 별도로 등록할 수 있으며 카탈로그 schema는 변경하지 않는다. 엔진 자체의 설치·구성·앱 파일 버전을 고정하지 않는다. [CPU 변환 및 기존 실행 환경 연동](../MALLOW-COMPAT.ko.md#cpu-변환-및-기존-실행-환경-연동-phase-08) 참조.
