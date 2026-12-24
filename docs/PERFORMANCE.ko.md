# 장시간 실행 및 그래픽 품질 검증

이 문서는 **측정 방법**이며 측정 완료 기록은 아니다. 실제 장비에서 동일한 버전·화면 배율·앱·전원 조건으로 비교하고 [VERIFICATION.md](../VERIFICATION.md)에 결과를 남긴다.

## 프로세스 측정

테스트용 Plasma Wayland 세션에서 마시멜로 셸을 실행한다. 시스템 모니터 또는 직접 실행한 터미널에서 **해당 셸 PID**를 확인한다. 다음 예시의 12345는 실제 PID로 바꾼다. 다른 프로세스를 자동으로 추측하거나 종료하지 않는다.

```sh
python3 -B tests/perf_probe.py --pid 12345 --duration 86400 --interval 30 > marshmallow-soak.jsonl
```

- 같은 사용자 소유의 대상 프로세스와 현재 살아 있는 하위 프로세스만 읽는다.
- 30초마다 경과 시간, 프로세스/스레드/파일 디스크립터 수, RSS MiB, CPU 사용량을 JSONL로 출력한다. 마지막 줄은 RSS 시작/최대/종료/변화량이다.
- CPU 100%는 논리 CPU 한 개가 완전히 사용된 경우다. 수집 간격 사이에 생성/종료된 프로세스의 CPU는 누락될 수 있다.
- RSS 합계는 공유 메모리를 중복 계산한다. 증가 추세는 누수의 단서이지 누수 확정 증거는 아니다.
- 선택적으로 `--pss`를 추가하면 Linux `smaps_rollup`의 비례 공유 메모리(PSS)를 MiB로 수집한다. 모든 관찰 프로세스의 PSS가 읽힌 경우만 합계를 기록한다. 누락 시 null과 읽힌 프로세스 수를 남기며, 완주한 유효 샘플이 모두 있을 때만 PSS 변화량/최대값을 출력한다. PSS는 VRAM이나 전체 세션 메모리가 아니며 RSS보다 수집 비용이 높으므로 장시간 간격에서만 사용한다.
- 파일 디스크립터 접근이 제한되면 null을 기록한다. PID가 종료되거나 재사용되면 결과를 구분하고 종료한다.
- 명령줄, 경로, PID, 파일명, 창 제목, 메모, 네트워크 이름은 결과에 포함하지 않는다. GPU/전력/프레임 시간은 측정하지 않는다.

## 반복 시나리오

1. 동일한 해상도/배율에서 10분 유휴 상태를 기록한다.
2. 앱 서랍, 제어 센터, 테마 공방, 위젯과 아일랜드를 반복해서 열고 닫는다. 100회 이상 동일한 순서를 사용한다.
3. 모니터 연결/해제, 화면 회전, KWin 재시작은 테스트 전용 세션에서만 수행한다.
4. 간소화·균형·정밀 품질을 각각 비교한다. 모션 선택과 테마는 동일하게 유지한다.
5. 충분한 유휴 상태 후 RSS/FD/스레드 수가 안정적인 범위로 돌아오는지 확인한다. QML profiler나 GPU 도구는 별도 사용한다.
6. 8시간·24시간 실행에서 시작/종료/피크와 오류를 기록한다. 실제 태블릿 배터리 비교는 충전 상태·밝기·사용 패턴도 함께 기록한다.

## 회귀 검사

```sh
python3 -B tests/test_perf_probe.py
python3 -B tests/shell_components.py --require-runtime --suite material_paint --suite settings
```

측정 스크립트는 대상의 설정을 변경하지 않고 stdout으로만 기록한다. 자동 수치 합격 기준은 실제 기준 장비의 반복 측정 뒤 결정한다.

## 실제 아일랜드 모핑 검증

실제 셸의 아일랜드가 보이고 정지한 상태에서 다음 명령을 실행한다. 테스트 전용 세션에서 `OUTPUT`을 실제 출력 이름으로, 120을 해당 화면의 실제 주사율로 바꾼다. 측정 자체는 활동을 실행하거나 설정을 변경하지 않는다.

```sh
# 저장소 루트
SHELL_PATH="$PWD/companion-shell/shell.qml"
OUTPUT='실제 출력 이름'
qs ipc --path "$SHELL_PATH" call "dock-$OUTPUT" beginIslandMotionProbe 120
# 알약을 여러 차례 펼침/접기. 각 회차에서 모핑이 끝나도록 기다린다.
qs ipc --path "$SHELL_PATH" call "dock-$OUTPUT" endIslandMotionProbe > island-motion.json
python3 -B tests/motion_report.py island-motion.json --json --require-island-geometry
```

- 30초 또는 240점까지, 실제 모핑 중에만 Qt FrameAnimation 콜백을 수집한다. 첫 콜백은 제외한다. 기본적으로 꺼져 있다.
- `ownerGeometry.widthChanges/heightChanges`는 안정된 화면/설정에서 각각 0이어야 한다. `morphRuns > 0` 및 유효 콜백을 확인한다. 이는 Qt 창 치수 변경의 증거이며 Wayland 버퍼 할당/컴포지터 present 횟수를 직접 재는 것은 아니다.
- 측정 중 화면/배율/예약 크기·유효 그래픽 품질 변경 또는 창 숨김은 해당 측정을 무효화한다. 소수 주사율(예: 59.94 Hz)과 DPR을 반올림하지 않고 기록하며 성공한 측정 결과는 한 번만 읽을 수 있다. 측정 실패나 샘플 없음은 정상 측정으로 간주하지 않는다.
- 동일 조건으로 60/120/144Hz 및 DPR 1/1.25/2, 가로/세로 화면을 비교한다. CPU/RSS는 위 perf_probe, GPU/전력/실제 present 및 buffer allocation은 KWin/드라이버 프로파일러의 별도 결과가 필요하다.
- 실제 터치/마우스로 독·아일랜드 경계 바깥의 다른 창이 클릭되는지, 축소 모션 전환 중 터치/키보드 입력이 유지되는지 확인한다. Alt+Tab 실제 KWin 렌더 및 메모 IME 보존도 기록한다.
- `--require-island-geometry`는 실제 모핑 콜백, 일치하는 주사율 메타데이터, 창 치수 변경 0회가 모두 확인된 경우에만 종료 코드 0을 반환한다. 프레임 성능 자체의 합격 기준은 아니다.
- `python3 -B tests/shell_smoke.py --require-runtime`은 독립 가상 KWin에서 실제 셸의 펼침/접기 및 이 크기 불변 게이트를 실행한다. 푸딩 재질을 사용하는 격리 설정에서 장식 캐시 게이트도 검사한다. 물리 GPU/입력 검증으로 간주하지 않는다.
- 측정 결과는 실제 장치에서 실행하기 전까지 미검증으로 둔다. 개인 화면 내용/출력 이름은 보고서에 넣지 않는다.

## 짝지은 프레임 콜백 비교

동일한 장비, 세션, 렌더러, 해상도, DPR, 주사율, 모션 레시피, 재질·그래픽 품질, 입력 기기, 시나리오에서 baseline/candidate를 번갈아 3회 이상 기록한다. 각 쌍의 콜백 샘플 수를 동일하게 맞춘다(각 60–240점). 라이브 아일랜드는 모핑 횟수도 동일해야 한다.

```sh
python3 -B tests/motion_report.py baseline1.json candidate1.json baseline2.json candidate2.json baseline3.json candidate3.json --paired --json
```

- 기록된 표시 환경 및 모션 메타데이터가 다르거나 핵심 정보가 누락되면 비교를 거부한다. 라이브 측정은 유효 그래픽 품질, 스튜디오 측정은 모션 품질, 드래그는 입력 기기 정보도 필요하다. 기존 반올림된 DPR 또는 라이브 그래픽 품질이 없는 보고서는 정밀한 비교를 위해 다시 측정한다. 같은 파일 또는 그 하드링크·심볼릭 링크는 독립적인 측정으로 세지 않으며 JSON 중복 키도 거부한다. 서로 다른 파일의 내용이 실제 독립 실행에서 왔는지, 도구에서 기록하지 않는 설정과 장비 상태가 동일한지는 실험자가 확인해야 한다.
- 각 실행의 p95/p99와 지연 비율을 먼저 계산하고, candidate−baseline 차이의 중앙값을 보고한다. 음수는 개선 방향이며 단위는 ms와 퍼센트포인트다. 길이가 다른 실행을 무작정 합치지 않는다.
- 이것은 Qt FrameAnimation 콜백 간격 비교이며 GPU present, 실제 드롭 프레임, 입력 지연, 통계적 유의성 또는 성능 합격 여부를 보장하지 않는다. 원본 보고서와 실험 조건을 보존한다.

## 모핑 중 장식 래스터 검증

진행 중인 일 및 시트의 크기·모서리 모핑은 MaterialDecoration의 기존 캐시를 스케일로 재사용한다. 활성화된 hold 중에는 기하 변화로 Canvas를 재작화하지 않으며, 정착 시 최종 크기·반경을 한 번 동기화한다. 사용자 테마/색/장식 변경은 기하 변화와 별도로 반영된다. 단순 그래픽 모드의 숨겨진 표면은 작업하지 않고, 다시 표시될 때 최신 크기를 사용한다.

```sh
python3 -B tests/shell_components.py --require-runtime --suite material_paint --suite island
```

고정 캐시 크기, 보류된 스로틀 작업, 정착 및 모션 줄이기 변경을 회귀 검사한다. 이 검사는 실제 물리 GPU의 텍스처 업로드 또는 프레임 시간을 직접 측정하지 않는다.

실제 셸에서 푸딩·유리 등 장식이 보이는 재질을 선택한 뒤 위 아일랜드 IPC 측정을 수행하면 `finishRaster`도 기록된다. 측정 중 테마/그래픽 품질은 바꾸지 않는다.

```sh
python3 -B tests/motion_report.py island-motion.json --json --require-island-finish-cache
```

- `visibleSamples`: 유효한 프레임 콜백 중 Canvas가 표시되고 사용 가능한 샘플 수. `heldSamples`: 그중 유효한 래스터 크기를 hold한 샘플 수. `comparedPairs`: 같은 모핑에서 연속으로 관찰된 hold 샘플 쌍 수. `rasterChanges`: 그 쌍 사이의 캐시 크기·반경 변경 횟수.
- `paintedDuringMorph`: 모핑 중 표시된 Canvas가 방출한 Qt painted 신호 수. 초기화·장식 변경에 따른 정상적인 페인트도 포함하며 GPU 업로드나 present 수가 아니다.
- 새 게이트는 창 치수 검증과 함께 표시된 샘플 2개 이상, 전체 표시 샘플 hold, 비교 가능한 연속 샘플 쌍 1개 이상, 관찰된 캐시 기하 변경 0회를 요구한다. 숨겨진/무재질/이전 버전 보고서는 합격하지 않는다. painted 횟수는 관찰값이며 이 게이트로 모든 페인트가 0회였다고 주장하지 않는다.

## 앱 보관함 재개방 및 아이콘 인덱싱

앱 보관함의 QML 인스턴스가 닫힐 때 해제되더라도 검색 인덱스와 최근 16개 검색 결과는
엔진의 LauncherCatalog 싱글턴이 재사용한다. DesktopEntries 변경 시 인덱스와 검색 캐시를
함께 교체하며, 검색 순서·초성·오타 복구와 카테고리 필터는 그대로 유지한다.
아이콘 인덱서는 유효한 우선순위 후보가 이미 있는 경우 하위 후보의 파일 검사와 URI 생성을
건너뛴다. 첫 후보가 깨져 있으면 다음 후보를 검사한다.

```sh
node --test tests/test_launcher_logic.js
node tests/benchmark_launcher_catalog.js
python3 -B tests/test_app_icons.py
python3 -B tests/shell_components.py --require-runtime --suite launcher --suite launcher_search
```

합성 벤치마크는 앱 1,500개, 빈 검색의 앱 보관함 100회 재개방에 해당하는 JS 작업량만 비교한다.
기존 경로는 매회 인덱스 및 순위를 만들고, 공유 경로는 최초 인덱스 구축을 포함한다.
실제 셸 시작·첫 페인트·아이콘 I/O·QML 객체 생성·Wayland 렌더링 시간은 포함하지 않는다.
실제 장치에서는 동일한 카탈로그와 화면 조건에서 앱 보관함의 첫 개방과 반복 개방,
설정·제어 센터·독의 표시 지연을 별도로 측정하고 p50/p95 및 냉/온 캐시를 구분한다.
전체 셸 로딩 100배 개선 여부는 이 실측 없이는 판정하지 않는다.

## 공통 모션 레시피 및 화면 로딩 측정

Config는 여섯 모션 채널의 해석 결과를 바인딩으로 공유한다. 설정과 채널이 달라지면
해당 값을 다시 평가하며, 미리 보기·외부 테마는 기존 resolver를 이용한다.
모션 설정의 숫자·선택 정의도 사전 인덱싱하여 매번 배열을 탐색하지 않는다.
모션 시간과 가속도, 접근성 옵션, 재질을 변경하지 않는다.

```sh
node --test tests/test_hig_motion.js
node tests/benchmark_motion_profiles.js
python3 -B tests/shell_components.py --require-runtime --suite motion
python3 -B tests/shell_smoke.py --require-runtime --latency-report --latency-repeats 20
```

JS 벤치마크는 타임라인 레시피를 여섯 채널, 12,000회 해석하는 합성 작업과
6회 해석한 뒤 재사용하는 작업을 비교한다. 실제 UI 수치가 아니다.
가상 KWin smoke의 `MM-LATENCY` JSON은 셸 시작 명령부터 IPC 대상 등록까지,
각 페이지의 첫 요청 및 앱 보관함·제어 센터·모양 설정·모션 설정의 반복 요청부터
`pageState` 준비 응답까지의 시간(ms), 원시 샘플 및 nearest-rank p50/p95를 기록한다.
기존 격리 테스트 환경을 이용하며 IPC 실행 및 100ms 폴링 오차를 포함한다.
첫 요청은 같은 세션 안에서의 첫 호출이며 콜드 부팅/첫 화면 페인트가 아니다.
실패한 측정은 누락시키고 complete=false를 출력하며 전체 smoke는 실패한다.
물리 장치의 독립 Wayland 세션에서 첫 페인트·입력 준비·렌더링을 별도 계측해야 한다.

## 제어 센터 지연 생성 및 페이지 준비 응답

저장된 Wi-Fi/블루투스 행, 소리 출력 행과 디스플레이 지도/상세 행은
해당 공개 영역을 처음 펼칠 때 생성한다. 이후 페이지가 살아 있는 동안 유지하여
닫힘 모션 및 기존 포커스 경로를 보호하고, 기기 변경 시 최신 데이터로 갱신한다.
클립보드·세션 도우미 카드는 '더 보기' 또는 명시적 클립보드 요청 때 생성한다.
공유 서비스와 안전 관련 동작은 지연시키지 않는다.

```sh
python3 -B tests/shell_components.py --require-runtime --suite controls --suite surface
python3 -B tests/shell_smoke.py --require-runtime --latency-report --latency-repeats 20
```

지연 측정은 기존 `pageState` 대신 `pageLoadState`를 사용하여 요청한 페이지의
Loader.Ready 및 itemPage 일치까지 기다린다. 기존 IPC 호환 동작은 보존한다.
비교하려면 양쪽 리비전에 같은 측정 기준을 사용해야 하며, 구 리비전의 외곽 시트
준비 응답과 새 리비전의 실제 페이지 준비 응답을 직접 비교하면 안 된다.
이 응답도 물리 화면에 표시된 첫 프레임을 의미하지 않는다.

## 네이티브 장치 서비스의 초기 응답

데몬은 NetworkManager, BlueZ, UPower, PowerProfiles 읽기를 동시에 시작한다.
이전에는 네 서비스가 모두 끝난 뒤 고정된 순서로 상태를 전송했지만,
이제 각 서비스의 읽기 완료 즉시 전송한다. 최대 4초의 서비스별 제한,
최초 읽기 전 신호 구독, 읽기 후 소유자 재검증, 실패 복구는 그대로 유지한다.
전체 초기 조회 종료 시간이나 셸 첫 페인트를 4초 단축한다는 의미는 아니다.

활성 D-Bus 서비스 소유자 확인은 NameHasOwner + GetNameOwner 대신
GetNameOwner 한 번으로 처리한다. 명확한 NameHasNoOwner 오류만 부재로
인정하고 다른 오류는 기존 실패 경로로 보낸다.
세션 서비스 상태는 ListNames의 단일 스냅샷에서 허용된 네 이름만 읽으며,
호출 실패 시 기존 NameHasOwner 조회로 돌아간다. 서비스는 활성화하지 않는다.

```sh
cargo test --manifest-path companion-shell/standalone/rust/Cargo.toml initial_readings_do_not_wait_for_slowest_service
cargo test --manifest-path companion-shell/standalone/rust/Cargo.toml private_bus_owner_and_session_snapshot_follow_live_names -- --ignored
```

첫 테스트는 느린 조회를 명시적으로 보류하여 나머지 세 응답이 독립적으로
도착하는지 검사한다. 두 번째는 격리된 D-Bus에서 소유자 등록/해제와
허용된 세션 서비스 상태를 검사한다. 물리 장치의 응답 지연은 별도 실측한다.

## 출력 수에 독립적인 기능 탐색

셸 시작 시 capabilities 브리지 요청을 ScreenShell마다 실행하는 대신
ShellRoot의 CapabilityMonitor 한 곳에서 실행한다. 출력이 N개이면
초기 실행 수는 N회에서 1회로 감소하며, 출력 추가/제거도 이미 완료한
탐색 결과를 버리지 않는다. 모든 출력은 동일한 상태를 바인딩으로 읽는다.
기존 Plasma 기능 병합, standalone 세션 권한의 실패 시 폐기, 재시도 지수
백오프와 명시적 새로 고침은 유지한다. 공통 BridgeProcess의 종료 및
JSON 검증을 거치므로 실패한 프로세스의 ok:true 출력은 수용하지 않는다.

```sh
node --test tests/test_shell_logic.js
python3 -B tests/shell_components.py --require-runtime --suite capability_monitor
python3 -B tests/shell_smoke.py --require-runtime --latency-report
```

두 출력에서 초기 브리지 호출 수 2→1, 네 출력에서 4→1이다.
이는 초기 호출 수에 대한 구조적 계산으로 셸 실제 시작 시간 개선율이 아니다.

## 선택된 글꼴만 초기 로딩 및 SVG URL LRU

설정 확정 전에는 번들 글꼴을 요청하지 않는다. 둥근 글꼴은 두 굵기,
SUIT는 가변 글꼴 하나, 시스템 글꼴은 번들 글꼴을 요청하지 않는다.
둥근 글꼴 읽기 오류 때만 SUIT를 대체 글꼴로 요청하며, 둘 다 사용 불가하면
시스템 글꼴을 사용한다. 초기 요청 파일 크기 합은 정상적인 기본 둥근 설정에서
3,679,244→2,094,224바이트(1,585,020바이트 감소), SUIT에서
3,679,244→1,585,020바이트, 시스템 설정에서 0바이트이다.
이는 요청된 파일의 크기이며 실제 디스크 I/O나 RAM 사용량이 아니다.

SVG 글리프의 256개 색상 URL LRU를 Map 삽입 순서로 관리한다.
동일 SVG URL과 색상 및 용량 정책을 유지하고 히트마다 수행하던
배열 indexOf/splice 탐색을 없앤다. Qt의 기존 이미지 캐시 키는 바뀌지 않으며,
GPU 텍스처 디코딩/업로드 횟수 또는 프레임 시간 개선을 보장하지 않는다.

```sh
node --test tests/test_glyph_cache.js
git show 47de098d5bfad16360defe841a0e8f5d030f76a1:companion-shell/GlyphCache.js > /tmp/mm-baseline-glyph-cache.js
node tests/benchmark_glyph_cache.js /tmp/mm-baseline-glyph-cache.js
python3 -B tests/shell_components.py --require-runtime --suite glyph_cache --suite settings
```

합성 V8 테스트에서 4,096개 색상 요청의 URL 결과가 일치했다.
256개 캐시 히트 300,000회 비교에서는 481→119ms(약 4.04배)를 기록했다.
실제 QML, GPU 및 디스크 콜드 스타트 시간은 별도 검증한다.

## 도크 실행 앱 인덱싱 및 장치 폴링 공유

도크 목록 구성은 실행 중인 ID 및 별칭의 최초 위치를 Map으로 한 번
인덱싱하고, 중복 앱은 Set으로 제거한다. 고정 순서, 첫 실행 ID, 별칭
충돌 및 동일 엔트리 객체를 보존한다. 도크 ListModel 동기화도 기존 버전과
키를 한 번 읽으므로 행마다 전체 모델을 순회하지 않는다.
실행 앱 1,500개/고정 앱 500개 합성 데이터에서 목록 구성 100회는
6,836→102ms(약 67배), 1,000개 결정적 입력에서 기존 출력과 일치했다.
이는 극단적인 합성 CPU 연산 사례로 일반 도크/셸 로딩 개선율이 아니다.

장치 상태는 Wi-Fi/블루투스/소리의 값과 공급자 존재 여부를 분리하여
실시간 상태 변화마다 skip-list가 새로 생성되지 않도록 한다.
추가 상세 뷰어가 연결될 때 이미 상세 조회를 사용 중이면 새 프로세스를
실행하지 않는다. 첫 뷰어, 실패 상태, 아직 스냅샷이 없는 경우는
기존 갱신을 유지하고 공급자 상실 시 기존 전체 fallback 조회를 유지한다.

```sh
node --test tests/test_dock_entries.js
python3 -B tests/test_device_state.py
python3 -B tests/shell_components.py --require-runtime --suite dock
```

## 숨겨진 그림자 렌더링과 날씨 배경의 지연 생성

그림자 Canvas는 깊이·강도·색상 변경을 한 이벤트 루프 턴에 합친다.
숨겨진 상태 또는 Canvas가 아직 준비되지 않은 경우 repaint를 요청하지 않고
dirty 상태만 남긴다. 다시 보일 때 최종 크기와 설정으로 갱신한다.
자동 geometry paint가 최신 상태를 이미 그렸다면 명시적으로 예약한 추가
paint를 생략한다. 동일한 최적화를 재질 Canvas에도 적용한다.
그림자 강도/모양/그래픽 품질 및 소프트웨어 렌더러의 기존 경로는 보존한다.

기본 테마 및 로컬 미디어 배경에서는 날씨 장면을 최초 생성하지 않는다.
날씨 모드를 선택할 때 Loader가 장면을 만들며, 이후 모드 변경 시에는
경과 시간과 눈 쌓임을 보존하기 위해 장면을 유지하고 프레임 타이머를 중지한다.
이 변경은 첫 생성 및 숨겨진 paint 요청 감소를 목표로 한다.
GPU 드로우 콜, 텍스처 업로드, 프레임 타임, RSS의 수치 개선은 아직 실측하지 않았다.

```sh
python3 -B tests/shell_components.py --require-runtime --suite material_paint --suite settings --suite weather_scene
```

## 다중 출력 오디오 스펙트럼 공유

기존 각 Island의 --audio-spectrum 프로세스와 parec/pw-record 하위 녹음기가
동일한 시스템 출력 모니터를 각각 분석했다. ShellRoot의 SpectrumState 하나로
통합하고 각 Island는 접힌 미디어 막대가 실제 표시되는 동안만 구독한다.
마지막 구독이 없어지면 분석기 실행 요청을 끄고 막대 값을 초기화한다.
동일한 양자화 프레임은 QML 상태를 다시 할당하지 않는다. 기존 6개 주파수 대역,
입력 검증, 감쇠 애니메이션, 정적 막대, 축소 모션 설정을 유지한다.

활성 출력 N개에서 분석기와 recorder 실행 수는 각각 N→1이다. 4개 출력에서는
중복 실행 수가 75% 감소한다. CPU 시간이나 전력 절감률을 의미하지 않는다.
독립 Island 테스트 및 기존 사용자 정의 컴포넌트에는 로컬 fallback을 유지한다.

```sh
python3 -B tests/shell_components.py --require-runtime --suite spectrum_state --suite island --suite ambient_motion
```

실기기에서 다중 출력, 출력 제거, 재생 정지, 창 가림과 reduced motion 상태의
분석기/recorder 종료 및 CPU 사용량을 검증한다.

## 배경 이미지/GIF 리사이즈 디코딩 요청 합치기

Qt Quick Image.sourceSize를 변경하면 같은 URL이라도 이미지가 다시 로드된다.
([Qt Quick 성능 가이드](https://doc.qt.io/qt-6/qtquick-performance.html)).
독립 세션의 배경화면은 출력/미리 보기 크기와 디코딩 크기를 분리한다.
유효한 미디어와 0보다 큰 가로·세로 크기가 처음 준비되면 즉시 읽고,
이후 resize burst는 120ms 안정화 후 최종 크기만 제출한다.
미디어 모드를 나가면 대기 중인 resize를 취소한다.
원래의 3840px 축별 제한과 미리 보기 2배 배율, 비동기 이미지 읽기,
PreserveAspectCrop, 밉맵 및 cache:false(GIF 전체 프레임 캐시 비활성화 포함)를
유지한다. 장시간 연속 resize 중에는 기존 해상도로 표시하며,
마지막 resize 후 최종 해상도를 요청한다. Qt의 실제 디코더가 소비하는
최대 메모리 또는 GPU 텍스처 사용량의 상한을 보장하는 것은 아니다.

확장 아일랜드 앨범 표지도 네이티브 창의 실제 presentationVisible을
확인해 숨겨진 창에서 이미지 로딩을 요청하지 않도록 한다.

합성 함수 검사: 60회 가로+세로 크기 변경(120개 distinct geometry event)을
한 resize burst로 공급하면 기존 직접 바인딩에서 최대 120회 sourceSize
변경에 해당하는 입력을 최종 1회 할당으로 통합한다. 실제 Qt 디코딩
실행 횟수, 화질 및 GPU 성능은 별도 실측한다.

```sh
python3 -B tests/shell_components.py --require-runtime --suite settings --suite island --suite ambient_motion
```

## 창 전환기 초기 UI 생성 지연 및 MRU 인덱싱

독립 세션의 각 NativeSwitcher는 로그인 직후에도 최근 사용 창 순서(MRU)를
추적하므로 상태 객체 및 전환 모션은 유지한다. 단, 숨겨진 전환 패널의
FocusScope, 재질, ListView, 레이블 등은 첫 Alt+Tab/Super+Tab 호출 시
동기적으로 생성한다. 첫 호출의 포커스/선택 스크롤을 onLoaded에서 처리하며,
다시 열 때는 기존 패널과 스크롤 뷰를 재사용한다. 닫기 애니메이션의
수명과 키보드 포커스는 기존 경로를 보존한다. 초기 객체 생성 감소와
첫 호출 지연 사이의 절충이므로 두 시간 모두 실측한다.

최근 창 추적에서 live ID membership은 Set으로, MRU 순위는 Map으로
조회한다. 열린 전환기에서 닫힌/교체된 창을 제거할 때 ID와 appId를 한 번
인덱싱한다. 이전과 같은 첫 순위, 동일 ID+appId 조건 및 선택 해제 정책을
유지한다. 중복 ID에서도 기존 any-match 의미를 보존한다.

```sh
python3 -B tests/shell_components.py --require-runtime --suite native_switcher
python3 -B tests/shell_smoke.py --require-runtime --latency-report
```

GPU와 전체 콜드 스타트, 실제 첫 Alt+Tab 시간은 별도 검증한다.

## 12차: CI 회귀 및 빠른 토글의 수명 경합 정리

11차 head 3aad79e의 CI는 7개 중 4개 성공/3개 실패였다.
QML은 81개 suite 중 73개 성공, 8개 실패였고 DeviceState 초기화와
start.sh 파일 목록 검사도 실패했다. 작업 중 main의 독립 수정이 브랜치에
통합되어 b6a5ec1까지 진행된 것을 확인했다. 이 시점에 글꼴의 빈 source
재설정 방지, 한국어 줄바꿈 테스트, 새 필수 파일 등록, 날씨 Loader의
onLoaded 바인딩 루프 및 스펙트럼 deferred deletion 테스트 수정이
이미 적용되어 있었으므로 덮어쓰지 않는다. 선택적 글꼴은 최초 로드된
파일을 이후 설정 전환에서도 유지한다.

추가로 DeviceState의 첫 읽기는 animation timer의 tick을 기다리지 않고
Component.onCompleted에서 요청한다. 상세 구독/주기적 polling은 유지한다.
제어 센터의 세션 카드와 창 전환기는 onLoaded 뒤 다음 turn에 visited를
설정하는 대신 최초 명시 요청 시 active를 latch한다. 동일 이벤트 턴에서
열고 닫아도 정상 패널을 즉시 파괴하지 않으며 세션 provider 제거는
기존대로 카드 해제와 요청 상태 초기화를 수행한다. 공유 오디오로 전환할 때
deferred deletion 전에 로컬 분석기 실행 요청을 즉시 끈다.
초기 조회 중복 방지와 창 전환기 즉시 취소 후 재사용 테스트를 추가했다.
새 head의 CI가 완료되지 않았으므로 실제 통과 여부는 미확인이다.

## 13차: 로딩 벤치마크 관측 품질 및 실패 보고

최신 main 통합으로 12차의 병합 충돌이 해소되었다. 기존 수정은 유지한다.
`shell_smoke.py --latency-report`의 MM-LATENCY schemaVersion 2는
runtime 미설치 및 초기 D-Bus/KWin/셸 실행 실패에도 complete:false와
원인을 기록한다. 일부 반복만 성공해도 samples/expected/complete를
보존한다. 첫 페이지 호출 및 반복 호출은 모두 pageLoadState의 :empty
확인 후 시작해 닫기 애니메이션이 섞이지 않도록 한다.
측정 전용 폴링 기본값은 기존 100ms에서 20ms로 줄이고
`--latency-poll-ms`(10–1000)를 명시할 수 있다. 일반 smoke는 100ms 유지.
측정값은 여전히 IPC 왕복 및 스케줄링 비용을 포함하며 첫 화면 페인트가 아니다.
백엔드(software), 가상 KWin, 출력 크기, 폴링 간격과 반복 수를 보고서에
포함한다. 이전 schema의 100ms 결과와 직접 배율을 계산하지 않는다.

```sh
python3 -B tests/test_shell_latency.py
python3 -B tests/shell_smoke.py --require-runtime --latency-report --latency-repeats 20 --latency-poll-ms 20
```

실기기 전체 시작 시간 및 100배 목표는 미검증이다.

## 14차: 화면 동작 설정 탭 최초 생성 지연

설정의 화면 동작 탭은 다른 탭을 열어도 강제로 생성되던 예외였다.
기존 SectionLoader의 방문 기반 정책에 통합하여 첫 진입까지 내부 UI를
생성하지 않는다. 초기 선택 탭도 방문 기록에 명시적으로 포함하므로
첫 전환 이후에도 사용자가 열었던 탭과 상태를 보존한다.
검색의 고대비/투명도 줄이기/움직임 줄이기 결과는 이미 behavior 탭을
선택한 후 포커스를 요청하므로 대상 컨트롤은 동기 생성된다.
motion 별칭도 같은 behavior 인스턴스를 사용한다.

정적 소스 기준 미방문 탭에서 ListRow 11개, Segmented 2개,
AdjustRow 1개, InteractionPreview 1개와 기타 레이아웃/자식 객체의
생성을 생략한다. 전체 Qt 객체 수나 로딩 시간 측정값은 아니다.
V8에서 실제 방문 기록 함수의 초기/탭 전환/재방문 상태를 검증하고,
설정 검색의 behavior 대상 3개가 해당 탭에 존재함을 확인했다.
Qt 회귀 테스트는 직접 진입, 초기 탭 재사용, 설정 변경 반영, motion 별칭,
탭 전환 이후 프로필 undo 유지 및 미방문 탭 미생성을 검사한다.

```sh
python3 -B tests/shell_components.py --require-runtime --suite settings --suite settings_sweep --suite launcher_search
```

첫 화면 로딩 일부가 첫 behavior 진입으로 이동하는 절충이며
실제 Qt 로딩 개선율과 전체 100배 목표는 미측정이다.

## 15차: 아일랜드 활동별 컨트롤 초기 생성 지연

아일랜드의 펼침 목표 높이는 실제 layout의 implicitHeight를 이용하므로
전체 펼침 UI를 첫 탭까지 지연하면 당김 제스처의 목적지 높이를 잃을 수 있다.
대신 타이머 및 미디어 영역은 해당 활동이 최초로 나타날 때 동기 생성한다.
초기 유휴 상태에서는 타이머 버튼 5개, 미디어 버튼 8개,
앨범 이미지 1개 및 탐색 바 1개와 관련 레이아웃/텍스트/하위 객체를 생성하지 않는다.
활동이 사라져도 최초 생성한 영역을 유지하며 기존 visible 조건으로 숨긴다.
미디어 편집 상태는 Loader 밖에서 null-safe로 읽어 자동 접기 및 스와이프
잠금을 유지한다. 기존 objectName과 입력/접근성 동작을 보존한다.
활동이 나타나는 시점에 생성 비용이 이동하며, 실제 객체 수와 콜드 스타트
시간은 Qt 런타임에서 측정해야 한다.

```sh
python3 -B tests/shell_components.py --require-runtime --suite island --suite ambient_motion --suite island_theme
```

## 16차: 선택적 백그라운드 조회를 첫 페이지 요청으로 이동

셸 시작 시 원격 데스크톱의 remote.py probe와 앱 꾸미기 실험실의
cli.py list가 사용자 요청 없이 실행되었다. ShellRoot의 공유 상태 객체는
유지하되 preloadProbe/preloadApps를 끄고, 각 페이지 최초 생성 시 기존
조회 경로를 사용한다. 원격 조회에는 모니터 및 저장 프로필, 키링 상태 등
관측 작업이 포함된다. 앱 목록 초기 요청은 공유 상태의 listRequested로
중복 방지하며 빈 성공 목록도 재조회하지 않는다. 수동 새로 고침은 유지한다.
독립 컴포넌트의 기본 preload 정책은 이전과 동일하다.
앱 실행과 사용자 지정 아이콘에 필요한 AppIcons overrides 조회 및 원본
아이콘 조회는 변경하지 않는다. 원격 연결 세션의 수명과 관리 작업도 유지한다.

두 페이지를 열지 않은 로그인에서는 위 두 Python helper 초기 실행을
생략한다. 실제 I/O 바이트/CPU 시간/콜드 스타트 개선율은 아직 측정하지 않았다.

```sh
python3 -B tests/shell_components.py --require-runtime --suite remote --suite app_lab --suite app_lab_transport
```

## 17차: 완료된 CI의 남은 회귀 검사 수정

16차 head 9f37c5a의 완료된 Actions는 7개 중 5개 통과, 2개 실패였다.
QML suite는 82개 중 80개 통과, 2개 실패였으며 Node의 창 전환기
상태 함수 fixture에는 새 panelLoader가 없었다. 다음과 같이 수정한다.

- 창 전환기 fixture에 실제 초기 active:false 상태를 추가하고 최초 호출
  뒤 활성화 여부를 검증한다. 기존 MRU/선택/창 재사용 검증은 유지한다.
- 아일랜드 새 인스턴스의 theme/media를 명시적 초기 속성으로 전달해
  동일 이름의 QML 속성이 fixture id를 가리는 문제를 제거한다.
- 네이티브 숨김/터치 테스트는 실제 morph, 크기, 내용 페이드 종료와
  화면/스크롤 내 터치 좌표를 확인한 뒤 렌더링된 버튼을 누른다.
  숨김 시 입력 취소 및 호출 금지 검증은 유지한다.
- 복구 스냅샷 테스트는 restore 중 내구성 있는 디스크 쓰기가 끝날 때까지
  최대 10초 동안 Qt 이벤트 루프와 Python worker를 번갈아 실행한다.
  기존 3초 timeout 발생만 확인되었으며 근본 원인은 아직 확정하지 못했다.
  실제 복원/권한/내용 검증을 약화하지 않는다.

이번 커밋은 회귀 테스트 및 fixture 변경이며 새 성능 수치를 주장하지 않는다.
실제 Qt 및 전체 CI는 새 head의 결과로 확인해야 한다.

## 18차: 아이콘 디렉터리 메타데이터 재사용

원본 아이콘 탐색에서 os.scandir의 DirEntry.is_file(follow_symlinks=True)를
이용한다. Linux 파일시스템이 디렉터리 열거 시 d_type을 제공하면 일반
파일의 별도 stat 조회를 피할 수 있다. 심볼릭 링크나 d_type 미지원
파일시스템은 대상 조회를 수행한다. 이미 선택한 하위 우선순위 아이콘 및
지원하지 않는 확장자는 정렬 대상에서 제외한다. 정렬/우선순위와
SVG/SVGZ/PNG/XPM 및 깨진 링크·디렉터리·FIFO 대체 정책은 유지한다.
직접 경로 Icon=/path 조회는 기존대로 유지한다.
파일 목록은 한 스캔의 관측값이며 스캔 도중 삭제된 일반 파일은 다음
갱신에서 반영될 수 있다. 영속 캐시는 도입하지 않는다.

모든 XDG root에 읽을 수 있는 index.theme가 없는 경우, 이전에는 첫 공유
탐색의 실패 뒤 각 root에서 index.theme를 다시 읽었다. 미조회 상태와
조회 결과 없음(None)을 분리해 스캔 내 중복 읽기를 제거한다. 이후 새
스캔에서는 변경한 인덱스를 다시 읽는다.

로컬 Python 3.13.5 합성 검사(2,000개의 SVG/PNG 중복과 2,000개 무관 파일,
대체·링크·FIFO 사례 포함): 기존과 동일한 아이콘 2,005개 선택,
collect의 Path.is_file 직접 호출 2,008→0회. 12회 교차 실행 중앙값
34.823→30.477ms(약 1.14배). OS 전체 stat syscall 수, 전체 초기 실행
시간 또는 실제 I/O 바이트는 측정하지 않았다. 전체 모듈 대신 동일 collect
함수로 검사한 결과이며 전체 회귀 테스트는 CI에서 확인한다.

```sh
python3 -B tests/test_app_icons.py
```

## 19차: 앱 카탈로그 변경의 보조 프로세스 실행 병합

DesktopEntries.applicationsChanged는 패키지 설치 또는 데스크톱 파일 갱신
중 여러 번 발생할 수 있다. 원본 아이콘의 기존 180ms debounce를 유지하고
실험실 override 조회에도 독립적인 180ms debounce를 적용한다.
초기 탐색은 즉시 실행하며 실험실의 명시적 아이콘/프로필 변경은 대기 중인
override 타이머를 취소하고 즉시 요청한다. 실행 중 발생한 요청은 완료 후
한 번 재조회하며, 오래된 완료 콜백이 이미 처리된 요청을 반복하지 않는다.
두 스캔의 요청은 서로 독립적이며 기존 아이콘/프로필 JSON 및 경로 선택을
변경하지 않는다.

실제 QML 함수 추출 V8 검사에서 100개의 catalogue 변경을 한 burst로
공급하면 debounce 만료 전 실행 0회, 만료 후 original/override 각 1회,
실행 중 추가 100개 변경은 각 1회 후속 실행으로 통합되었다.
명시적 갱신 및 오래된 완료 콜백도 검사했다. 이벤트 패턴에 따른 요청
수 검증이며 실제 프로세스 시간/전체 콜드 스타트 측정은 아니다.
초기 부하 감소가 아니라 설치/갱신 시 중복 실행 감소가 주목적이다.

```sh
python3 -B tests/shell_components.py --require-runtime --suite app_icon_refresh
```

18차 head 1f01c43의 GitHub Actions 7개는 모두 성공했다.
새 커밋의 실제 Qt 회귀 검사 및 전체 100배 속도 목표는 별도 검증한다.

## 파일 관리자 — 비공개 폴더 복사 디렉터리 동기화 병합

완성본을 배타적으로 공개하는 기존 폴더 복사에서만 파일별 부모 디렉터리
동기화를 지연한다. 파일 데이터는 각각 fsync하고 모든 비공개 디렉터리를
자식부터 부모 순서로 동기화한 뒤 기존 검증과 배타적 rename을 수행한다.
공개 이후 staging 및 목적지 동기화, 실패 경고, 취소, 원본/스테이징 식별 검증,
단일 파일 및 다중 독립 파일 복사의 동기화 정책은 유지한다.
공개 전 디렉터리 동기화 실패 시 폴더를 공개하지 않는다. 비공개 임시
작업 중 전원 손실 후 중간 상태를 복구하는 기능은 제공하지 않는다.

Linux overlayfs 임시 폴더, Python 3.13.5, 5개 하위 폴더에 각각 4KiB
파일 40개(총 200개)를 복사한 결과 파일 fsync 200→200회,
디렉터리 fsync 208→8회, 전체 408→208회였다. 실제 fsync를
호출하는 계측이며 9회 교차 실행 시간 중앙값은 228.738→171.011ms였다.
원본 생성 및 결과 삭제 시간은 제외한다. 물리 SSD/HDD, 네트워크 저장소,
전원 손실 내구성 및 Qt 표시 시간은 미검증이다.

원본 모듈 6개와 기존 테스트 2개의 Git blob SHA를 대조해 로컬 실행했다.
새 회귀 테스트는 기존 코드의 중복 동기화 14회로 실패했고, 변경 후
단일 파일/폴더 복사 테스트 22개가 모두 통과했다. 전체 CI는 별도 확인한다.

```sh
python3 -B -m unittest discover -s apps/native/tests -p 'test_files*copy.py' -v
```

## 파일 관리자 — 탐색과 미리보기 작업 격리

폴더 조회와 명시적 빠른 미리보기는 각각 최대 한 작업을 실행하는 별도 worker를 사용한다. 미리보기를 닫거나 폴더를 이동하면 기존 결과는 폐기하되, 이미 실행 중인 파일 읽기/디코딩을 강제로 중단하지 않는다. 완료 전 새 미리보기를 쌓지 않으며 탐색(뒤로/앞으로 포함)은 그 완료를 기다리지 않는다. 두 worker는 앱 종료 시 정리한다. 파일 검증과 읽기 상한은 기존 정책을 유지한다.

```sh
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -B -m unittest apps.native.tests.test_qml.QmlTests.test_files_navigation_does_not_wait_for_cancelled_preview -v
```

회귀 검사는 테스트 대역으로 디코딩을 의도적으로 보류한 채 닫기, 폴더 이동, 뒤로/앞으로, 늦은 결과 폐기 및 새 미리보기를 확인한다. 실제 저장 장치의 지연이나 이미지 디코딩 속도 측정은 아니다. 실기기에서 큰 지원 이미지 미리보기를 닫자마자 로컬 폴더로 이동하는 동작을 비교하며, 네트워크 파일시스템 자체의 느린 조회나 앱 종료 대기는 여전히 발생할 수 있다.

## 20차: 동일 조건의 버전 간 시작/페이지 로딩 비교

main의 신규 3개 커밋(16개 경로)이 기존 최적화 변경 경로와 겹치지 않아
원본 blob 및 mode를 그대로 통합했다. 강제 push는 하지 않았다.

기준 버전과 개선 버전은 동일한 최신 측정 harness로 별도의 임시 HOME,
D-Bus, 가상 KWin에서 번갈아 실행한다. 기존 버전에 pageLoadState가
없으므로 비교 전용 모드는 양쪽 모두 pageState를 이용하며 앱/제어 센터/
외형/모션의 최초 호출과 반복 호출, 시작 IPC 응답까지를 측정한다.
이는 내부 페이지 Loader 완료, 첫 화면 픽셀 표시 또는 실제 Wayland
독립 세션 로그인 완료를 뜻하지 않는다. 기존 단일 측정은 더 엄격한
pageLoadState를 유지하며 두 종류 결과를 혼합하지 않는다.
매 실행의 raw samples, revision, 측정 조건과 누락된 결과를 보존하고
불완전하거나 측정 조건이 다른 보고서는 배율을 생성하지 않는다.
반복 샘플을 합쳐 nearest-rank P50/P95를 계산한다. OS 페이지 캐시를
강제로 비우지 않으므로 새 프로세스 시작(완전한 디스크 cold cache 아님)이다.

실제 Quickshell/KWin이 설치된 머신에서 최신 PR checkout으로 실행:

```sh
git worktree add --detach ../mm-baseline d194987e24c3657166278274eab4c8d550a322c2
python3 -B tests/benchmark_shell_latency.py --baseline ../mm-baseline --candidate . --runs 5 --repeats 10 --poll-ms 20
python3 -B tests/test_shell_latency.py
```

출력 MM-COMPARISON은 양쪽 revision과 전체 raw 보고서를 보관한다.
이 환경에는 qs/kwin_wayland가 없으며 github.com 직접 checkout은 DNS
오류로 불가하여 실제 측정값은 확보하지 못했다. 전체 100배 목표는 미검증이다.


## 이미지 팔레트 — 투명도별 중복 CAM16 변환 제거

기존 최대 64×64 샘플, RGBA 히스토그램, 투명도 160 미만 제외 및 개별 가중치·순회 순서를 유지한다. RGB에만 의존하는 HCT 변환을 이미지별로 재사용한다. 캐시는 함수 호출 내에 한정되며 이미지 간 보존하지 않는다. HCT 변환 호출은 유효 RGBA 종류 수에서 RGB 종류 수로 줄어든다. 불투명하고 모든 색이 다른 사진에서는 호출 수 감소가 없다.

합성 4색×96단계 투명도에서 변환 384→4회. 기존 수식과 스코어링 부분을 옮긴 로컬 Python 비교에서 100개 무작위 4096픽셀 배열의 가중치·벡터가 정확히 일치했다. 합성 384픽셀 스코어링 중앙값 2.289→0.317ms (100회×5번). 이미지 디코딩, gamut solver, UI는 미포함이며 실제 전체 처리 지연은 미측정이다.

```sh
python3 -B tests/test_session_extras.py
```

## 파일 관리자 — 썸네일 완료 이벤트 전달

격자 보기의 기존 128px 썸네일 전용 worker, 96개/8MiB LRU 및
최대 48개 가시 요청을 그대로 사용한다. 이전에는 40ms 타이머가 완료를
확인한 다음에만 다음 작업을 시작했다. 이제 Future 완료를 Qt 큐에 전달해
호스트 스레드에서 결과를 반영하고 다음 작업을 요청한다. 이미 완료된 Future도
동기 재진입하지 않는다. 화면 밖으로 밀려난 작업의 세대 검사, 스크롤 중 일시
정지, 명시적 미리보기 우선권, 창 종료 및 기존 파일 식별 검증은 유지한다.
새 worker, 추가 병렬 디코딩, 디스크 캐시, 유휴 폴링은 추가하지 않는다.

빠른 작업 48개의 기존 타이머 주기 합은 명목상 1,920ms다. 이는 타이머
기반 직렬 전달의 구조적 계산이며 실제 절감 시간, 전체 디코딩 시간 또는 첫
프레임 측정값이 아니다. 실제 기기에서는 같은 파일·뷰포트·배율에서 냉/온
캐시를 구분해 첫 썸네일과 마지막 가시 썸네일 표시까지의 p50/p95를 비교한다.

```sh
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -B -m unittest discover -s apps/native/tests -p test_qml.py -k thumbnail -v
python3 -B -m unittest discover -s apps/native/tests -p 'test_files*.py' -v
```

회귀 검사는 타이머 이벤트를 처리하지 않고 Qt queued call만 전달하여,
즉시 완료된 Future와 다른 스레드에서 완료된 Future, 일시 정지/재개, 가시
영역 교체, 종료 전에 큐에 들어온 결과를 확인한다. Qt 런타임 및 실제 기기에서
실행하기 전까지 검증 결과나 속도 개선율을 확정하지 않는다.

## 파일 관리자 — 자연 이름순 재사용으로 크기·수정일 정렬 가속

디렉터리 스캔이 보장하는 자연 이름순을 스냅샷에 표시하고, 크기순·수정일순의
첫 캐시 생성에서 안정 정렬의 동률 순서로 재사용한다. 폴더 우선, 파일 수치 내림차순,
링크·특수 파일 후순위 및 자연 이름 동률 기준은 그대로 유지한다. 보장 표시가 없는
스냅샷은 기존 자연 이름 키를 계산한다. 기존 탭별 정렬·검색 캐시와 스캔 상한,
파일 식별 및 권한 검사, UI 토큰은 변경하지 않는다.

이전 측정 기록의 실행 근거를 확인할 수 없어 재측정 결과로 대체한다.
원본/변경 files.py의 Git blob SHA를 대조한 후 Python 3.13.5에서 AST로
정렬 관련 함수를 추출해 실제 실행했다. 5,000개 합성 행(결정적 seed 2026)의
두 정렬에서 자연 이름 키 계산 10,000→0회, 21회 교차 실행 중앙값
21.072→2.574ms(약 8.19배). 20개 데이터셋의 480개 검색·정렬·숨김
조합에서 결과와 행 객체 동일성을 확인했다. 정렬/필터 연산만 측정했으며
실제 디스크 스캔, Qt 모델 전달 및 렌더링 시간은 제외한다.
기존 head의 Native apps / MallowKit CI는 성공했다. 새 head CI는 별도 확인한다.

```sh
python3 -B -m unittest discover -s apps/native/tests -p 'test_files*.py' -v
```

## 파일 관리자 — 압축 Blender 썸네일의 순방향 읽기

GZIP/Zstandard 해제 스트림에서 기존 썸네일 파서가 건너뛰는 REND
데이터를 누적하지 않는다. 순방향으로 필요한 구간만 복사하며,
이미 지나간 데이터로 되돌아가는 요청은 거부한다. 기존 16MiB
압축·해제 상한, 4096단계 상한, Zstandard 윈도 상한, 블록·픽셀 제한,
파일 식별 검증 및 압축 해제 오류 처리는 유지한다. 압축 해제 자체를
건너뛰는 것은 아니며 실제 REND 크기가 작으면 절감량도 작다.

원본 GitHub blob 해시와 일치하는 Python 모듈 3개 및 기존 테스트 2개를
로컬에서 실행했다. 8MiB+7바이트의 합성 REND 블록과 1×2 썸네일에서
Python 3.13.5 기준 tracemalloc 피크의 7회 중앙값은 GZIP
9,264,317→343,295바이트, Zstandard 9,370,468→449,259바이트이다.
별도 21회 교차 시간 측정 중앙값은 GZIP 18.347→17.626ms,
Zstandard 1.768→1.293ms였다. 입력 압축과 기대 결과 생성은
측정에서 제외한다. 실제 Blender 파일 분포, 네이티브 해제기 내부
메모리, 전체 프로세스 RSS, Qt 표시 지연은 측정하지 않았다.

```sh
python3 -B -m unittest discover -s apps/native/tests -p 'test_files_blend*.py' -v
```

새 메모리 회귀 테스트는 기존 코드의 두 압축 형식에서 실패했고,
변경 후 경계 교차·잘린 스트림 검사를 포함한 15개 테스트가 통과했다.
실제 Qt 및 전체 파일 관리자 검사는 CI에서 확인한다.

## 파일 관리자 — 가시 썸네일 경로 조회 인덱스

최대 48개 가시 항목의 경로→키 인덱스를 가시 영역 교체/식별 변경에만
다시 구축한다. 썸네일 표시 요청은 기존 인코딩 문자열을 직접 조회하며
추가 이미지 복사나 영속 캐시는 없다. 실패·초기화·세대 토큰 및 중복
경로의 최초 키 선택 정책은 유지한다.

Python 3.13.5에서 가시 48개+범위 밖 1개, 1,000회 반복(49,000회 조회),
11회 교차 실행 중앙값 57.774→4.722ms. 조회 함수만 측정했으며
가시 범위 재구성, QML 이미지 디코딩·프레임 시간은 제외한다.
결정적 무작위 10,000단계의 가시 영역/초기화/완료 결과와 기존 동작을
비교하고 신규 회귀 2개를 확인했다. Qt 및 전체 CI는 별도 검증한다.

## 파일 관리자 — 공개 이후 식별 재검증

단일 파일/일괄/프로젝트 폴더 복사와 동일 파일시스템 이동의 마지막
동기화 이후 선택한 대상 경로 및 공개 항목 식별을 재검증한다.
동기화 실패 경고와 경합으로 인한 결과 불확실 상태를 구분한다.
관찰한 교체를 성공으로 처리하지 않고 기존 상태 확인 경로로 전달하며,
일괄 작업은 해당 항목을 완료에 포함하지 않고 중지한다. 이미 공개된
항목을 자동으로 삭제하거나 되돌리지 않는다. 폴더는 검증된 루트 FD를
공개 완료까지 유지하되 모든 자손을 다시 스캔하지 않는다.
외부 쓰기와 검증은 원자적이지 않으며 관찰한 교체만 감지한다.

Linux 실제 임시 파일 및 fsync를 사용한 신규 경합 테스트 8개 모두
이전 결합 구현에서 실패하고 변경 후 통과했다. 이전 49개와 결합한
격리 테스트 57/57 통과. 전체 CI 및 실제 Qt/Wayland는 별도 확인한다.

## 파일 관리자 — 복사 선택 및 PNG 인코딩

#851의 5,000개 합성 행 복사 계획 및 선택 제한 측정, #878의 PNG 행
분할 압축·CRC 증분 계산 및 작은 이미지 단일 압축 경로를 통합한다.
성능 수치와 입력 조건은 해당 PR에 기록되어 있으며 화면 지연이나
전체 프로세스 RSS를 의미하지 않는다. 기존 코드와 테스트 blob을
그대로 재사용한다.

## 그래픽 품질에 따른 반복 재질 디테일

니트의 실, 종이 섬유, 꿀의 벌집, 마시멜로 기공 및 스티치 효과는 동일한 가장자리 배치 계산을 사용한다. 균형 품질은 상세 품질 대비 간격 1.6배, 개수 상한 1/2을 적용한다. 직선 가장자리가 짧으면 생략하고, 큰 화면에서는 제한된 개수를 전체 가장자리에 고르게 배치한다. 기본 광택·확산광, 중앙 대비 마스크, 색, 강도, 입력 영역은 유지한다. 간소화 품질은 기존대로 재질 Canvas를 숨긴다.

```sh
node --test tests/test_edge_detail.js
python3 -B tests/shell_components.py --require-runtime --suite themes --suite material_paint
```

실제 픽셀 품질 및 GPU 시간은 동일한 재질, 화면, 배율, 모션으로 별도 비교한다. 합성 경로 호출 감소를 실제 FPS 향상과 동일시하지 않는다.

## 작업 관리자 — 세대별 목록과 명시적 GPU 조회

같은 세대에서는 검색·정렬·트리 구성 결과를 한 번 계산해 재사용합니다.
스냅샷이나 표시 조건이 바뀌면 동기 Qt 신호를 보내기 전에 세대를 갱신합니다.
행별 토큰과 권한은 조회 시 계산하며, 새 리소스가 공개되기까지 갱신과 종료
요청의 중복 실행을 차단합니다.

최근 CPU 기준값을 재사용해도 명시적인 Intel·NVIDIA 상세 조회는 CPU·프로세스
판독과 병렬로 실행합니다. 일반 갱신은 기존 작업 스레드만 사용합니다.
`CLOCK_BOOTTIME`이 절전 간격을 포함하므로 오래된 기준값은 폐기합니다.
CPU 판독이 실패하면 GPU 작업과 합류한 뒤 기준값을 폐기합니다. 선택적 GPU
오류에서는 GPU만 미확인으로 표시하고 완성된 CPU·메모리 결과와 기준값을
유지합니다. GPU와 CPU 수치는 각각의 관측 시점에서 얻은 값입니다.

## #478 / #517 / #753 성능 변경 감사 (2026-12-09)

비교 기준 HEAD `3d6fad2e74096b6ea214a21e4365a862c1d33214`, 브랜치 끝은
#478 `3085e033`, #517 `f85bcb7c`, #753 `962fb6d8`이다. 공유 작업 공간의
다른 변경과 부모 소유 Launcher/Shelf/Catalog 변경을 보존했다.

| 변경 | 최종 처리 |
| --- | --- |
| #478 최초 가시 사용 시 Canvas 생성 | 채택. `MaterialSurface`는 현재 `FinishPolicy.raster()`를 통과한 최초 가시 사용 시에만 Canvas를 생성하고 이후 숨김·품질·강도 변경에서도 재사용한다. 명시적인 surface 목표 치수와 크기를 강제하지 않는 Loader로 기존 throttle/hold를 유지한다. |
| #478 과거 직접 재질 조건식 | 최신 #738/#749/#1208 MaterialFinishPolicy로 대체된 조건이므로 적용하지 않았다. 고대비·배터리 simple·의미 색상·투명도 정책과 강도 편집 시 Canvas 수명은 유지한다. |
| 공유 런처 index/ranking | 이미 통합. 기존 `test_catalog_is_shared_and_invalidates_when_applications_change`가 재열기 동일성과 카탈로그 교체 시 무효화를 검증하므로 재도입하지 않았다. |
| #517 entries 투영·최근 ID lookup 및 #753 탐색 캐시 | 별도의 미통합 개선이지만 소유 범위 밖이다. `LauncherLogic.createCatalogAccess`와 singleton access가 먼저 필요하므로 존재하지 않는 access를 참조하는 Launcher 단독 패치는 적용하지 않았다. |
| #753 AppearanceColors 변환 재사용 | 구현은 소유 범위 밖. 현행 WCAG 수식·invalid 색·빈 배열 Infinity·sparse 배열 NaN을 지키는 호환성 검사 3개만 추가했다. |
| 기타 목록·로딩·백엔드 | 소유 범위 밖. #1234 이벤트 기반 전달·병렬 capability probe와 #1253 밀집 목록 재정렬 개선을 보존하며 과거 파일로 교체하지 않았다. 모든 개별 후보가 이미 통합됐다는 뜻은 아니다. |

`finishRaster`는 최초 생성 전 null이다. 부모/recording 작업자가 소유한
`ScreenShell` 계측에는 onPainted의 `finishRaster && finishRaster.visible`와
sampleFinish의 `!raster || !raster.visible || !raster.available` 검사가 필요하며
recording 작업자가 두 검사를 적용한 것을 확인했다. 이 감사는 ScreenShell을 직접 수정하지 않았다.

런처의 후속 작업은 공유 index/ranking을 유지한 채 세대별 lazy ID lookup과
최대 16개 entries 투영 LRU를 추가하는 것으로 제한할 수 있다. 카탈로그 교체 시
access도 교체해야 한다. #517 전용 `benchmark_launcher_reopen.js`는 HEAD에
없으며 미실행이다. 기준도 index/ranking을 재사용해야 하며 측정 대상은 추가
배열/lookup 준비 비용이다. 이를 실제 Qt/Wayland 재열기 시간으로 해석하지 않는다.

새 QML 회귀는 장식 없는 표면, 최초 숨김 및 숨긴 부모, 고대비, simple,
배터리, 의미 색상, 투명 fill에서 생성하지 않음과 해제 후 최신 치수 생성,
최초 Canvas 재사용, 강도 0 레시피 수명 보존을 검사한다. 기존 구현에서
예상된 null 비교 7건이 실패한 뒤 구현했다. 기존 소형 표면 테스트의
호스트 페인트 시간 가정(WSL에서 6ms > 4ms)은 테스트에만 Infinity 임계값을
지정해 비스로틀 경로를 선택하도록 안정화했으며 제품 임계값은 변경하지 않았다.

WSL Marshmallow의 `/home/dev/.venvs/marshmallow/bin/python`과 Node로 실행한다.
시스템 python3에는 Qt가 없으며 실제 테스트는 기존 Qt 6.12.1 venv를 사용한다.

```sh
/home/dev/.venvs/marshmallow/bin/python -B tests/shell_components.py --require-runtime --suite material_paint --suite theme_lab --suite themes --suite island
node --test tests/test_appearance_colors.js tests/test_launcher_logic.js tests/test_list_sync.js tests/test_edge_detail.js tests/test_material_finish_policy.js
```

Qt 6.12.1 offscreen/software 검사에서 material_paint 24/24, island 47/47,
theme_lab 22/22, themes 74/74로 총 167개 및 suite 4/4가 통과했다.
최종 결합 검사도 controls 137개, launcher 32개, material_paint 24개,
recording_results 6개, recording_state 16개로 총 215 통과/0 실패,
suite 5/5 통과이며 QML 경고가 없었다. 관련 JavaScript는 83/83 통과했다.
앞선 실제 전체 Node 실행은 933 통과/14 실패(총 947)였다. 부모가 보고한
임시 CRLF 읽기 정규화 실험에서는 관련 6개 파일 65 통과/1 실패로 동일 HEAD
archive 기준과 같았다. 이는 실제 전체 Node 결과를 대체하지 않는다.
실제 Wayland 세션, 물리 GPU·RSS·첫 표시 지연은 미측정이며 속도 배율을 주장하지 않는다.

전체 Node 실패 파일은 `test_app_lab_transport.js` 8개,
`test_profile_launch_queue.js` 2개, `test_favorite_launcher_route.js`와
`test_pairing_recovery.js` 각 1개, `test_shortcut_catalog.js` 1개,
`test_hig_motion.js`의 `audited shell consumers cannot silently restore old HIG bypasses`
1개다. 앞의 13개는 CRLF 읽기 정규화 실험에서 해소됐으며 마지막 실패는 HEAD에서도 재현됐다.
추가 `launcher_search` 검사는 72 통과/1 실패다.
소유 범위 밖 `tests/qml/tst_launcher_search.qml`의
`test_scoped_search_requires_enter_and_routes_selected_root`는 새 문서 열기 검색
명령을 반영해 기대값 `search-all`을 `search-all-open`으로 바꾸어야 한다.

## 창 상태 전달 경로 — 데몬 경유와 컴포지터 IPC 직접 구독 (2026-12-10)

데몬 기능을 컴포지터로 옮기기 전에 창 상태 전달 단계가 병목인지 측정했다.
`compositor/tests/headless/event_latency.rs`(`#[ignore]`)는 headless
`marshmallow-compositor`에서 실제 Wayland 클라이언트로 창을 연결(map)하고 닫는다(unmap).
측정 기준점은 그 commit을 보낸 시각이다. shm 버퍼 파일 생성은 클라이언트 비용이므로
기준점 전에 끝내고 따로 기록한다. 같은 변화가 아래 두 경로에 도착한 시각을 비교한다.

- A: `marshmallow-daemon`(HEAD `cf9144f2`, `MARSHMALLOW_COMPOSITOR=marshmallow`)이
  wlr-foreign-toplevel로 받아 stdout에 쓴 창 레코드 한 줄
- B: 컴포지터 IPC `subscribe`의 `windows_changed` 이벤트, 그리고 직접 구독하는
  소비자에게 필요한 `windows` 재조회 응답까지(이벤트에는 개수만 들어 있음)

WSL2 `Marshmallow`(커널 6.6.87.2, 32 스레드)에서 release 빌드, pixman 렌더러로
200라운드·라운드 간격 20 ms를 4회 실행한 결과의 범위다.

| 단계 | A 데몬 p50 / p95 | B 이벤트 p50 / p95 | B 이벤트+조회 p50 / p95 |
| --- | --- | --- | --- |
| map | 0.53–0.59 / 0.68–0.77 ms | 0.36–0.41 / 0.47–0.57 ms | 0.54–0.61 / 0.73–0.83 ms |
| unmap | 0.26–0.31 / 0.35–0.41 ms | 0.15–0.18 / 0.20–0.27 ms | 0.28–0.33 / 0.37–0.42 ms |

라운드 간격을 600 ms로 늘려 열기·닫기 애니메이션이 끝난 뒤 측정한 3회와
`--headless-gles` 2회도 p50·p95가 같은 범위였다.

결론:

- 데몬을 거치는 비용은 IPC 이벤트보다 약 0.15 ms 늦은 수준이다. 직접 구독해도 전체
  목록을 다시 조회해야 하므로 실제로 쓸 수 있는 B(이벤트+조회)와 A는 차이가 없다.
- 이 측정에서 창 상태를 컴포지터 IPC 직접 구독으로 옮길 근거는 확인되지 않았다.
- 첫 측정(기준점이 버퍼 생성 전)에서 보인 map p95 약 16 ms의 꼬리는 기준점을 옮긴 뒤
  12회·2,000라운드 넘게 다시 나타나지 않았다(8 ms 초과 0건). 같은 실행들의 버퍼 생성
  시간은 최대 3.5 ms였다. 따라서 그 꼬리는 컴포지터의 map·발행 처리가 아니다. 다만 당시
  측정 구간에 포함된 클라이언트 버퍼 생성과 WSL 호스트의 일시적 부하 중 어느 쪽이
  원인이었는지는 구분하지 못했다.
- 직접 조회 경로(B 이벤트+조회)에서만 실행마다 한 번씩 14–37 ms의 최대값이 나왔다.
  반복 실행에서 같은 라운드(#43, #107)에 자주 걸렸으며 원인은 조사하지 않았다. 데몬
  경로(A)의 최대값은 1.7 ms 이하였다. 직접 구독으로 전환한다면 먼저 확인해야 할 항목이다.

측정하지 않은 범위: QML이 레코드를 받아 JSON을 해석하고 모델을 갱신하는 비용(데몬은
변화마다 전체 스냅샷을 보내므로 창 수에 비례), 창이 많을 때, 실기기 DRM 세션, 데몬의
D-Bus 서비스 경로.

```sh
MARSHMALLOW_BENCH_DAEMON=/path/to/marshmallow-daemon MARSHMALLOW_BENCH_ROUNDS=200 \
MARSHMALLOW_BENCH_GAP_MS=20 MARSHMALLOW_BENCH_ARGS= \
cargo test --locked --release --manifest-path compositor/Cargo.toml --test headless \
    event_latency -- --ignored --nocapture
```

## 외부 도구·Python 도우미와 컴포지터 내장 경로 (2026-12-10)

`tests/benchmark_native_paths.py`는 headless `marshmallow-compositor` 하나에서 셸이 실제로
쓰는 도우미 경로, 그 안의 외부 도구만 실행한 경우, 컴포지터 IPC를 번갈아 측정한다.
WSL2 `Marshmallow`, Python 3(시스템), Ubuntu noble의 `grim` 1.4.0, `wlr-randr` 0.3.0,
`gammastep` 2.0.9를 `apt-get download`로 받아 사용자 폴더에 풀어 썼다. 40라운드씩
3회 실행한 p50 범위다.

| 기능 | 셸 경로 | 외부 도구만 | 컴포지터 IPC |
| --- | --- | --- | --- |
| 전체 화면 스크린샷 | `capture.py` 159–202 ms | `grim` 31–39 ms | `action screenshot` 12–14 ms(PNG 완성까지) |
| 출력 정보 읽기 | `outputctl.py --preview` 229–325 ms | `wlr-randr` 1.9–2.2 ms | `outputs` 0.20 ms |
| 출력 배율 적용 | — | `wlr-randr --scale` 1.7–1.9 ms | 없음 |
| 야간 조명 시작 | `gammastep` 시작부터 감마 지원 판정까지 3.2–3.5 ms | | 없음 |

기준선: 빈 프로세스 실행 0.8–0.9 ms, `python3 -B -c pass` 15–22 ms.

결론:

- 네이티브 C 도구 자체의 실행·접속 비용은 2–4 ms다. 이 도구들을 컴포지터 안으로 옮겨서
  줄일 수 있는 시간은 작다. 출력 적용과 야간 조명은 옮길 근거가 없다.
- 지연의 대부분은 Python 도우미 안에 있다.
  - `outputctl.py --preview`: 적용 가능 여부를 판단하는 `managed_socket()`이 `bridge.py`를
    import한다. `-X importtime` 기준으로 이 import만 약 125 ms다. 실제 `wlr-randr`
    호출은 약 3 ms다.
  - `capture.py`: `grim`의 종료를 `Popen.wait(timeout=…)`로 기다린다. cProfile 기준으로
    이 대기의 `time.sleep` 폴링이 약 110 ms였다(`grim` 자체는 30–40 ms).
  - 두 비용은 컴포지터 이전 없이 도우미 안에서 줄일 수 있고, 모든 컴포지터에 적용된다.
- 컴포지터 IPC 스크린샷은 `grim`보다 약 20 ms 빠르다. 다만 기능이 같지는 않다.
  `capture.py`의 임시 폴더 저장, 이미지 검증, 이름 규칙, 영역·현재 출력 선택은
  IPC `screenshot`에 없다.

측정하지 않은 범위: 실제 감마 적용(헤드리스 WSL에 vkms·DRM 없음), `slurp` 영역 선택
(사람의 입력 필요), 관리 세션의 `MARSHMALLOW_SESSION_CONTROL` 소켓 왕복(이 측정에서는
해당 환경 변수가 없어 즉시 실패), 실기기.

```sh
python3 -B tests/benchmark_native_paths.py --compositor PATH/marshmallow-compositor \
    --daemon PATH/marshmallow-daemon --tools-bin DIR_WITH_grim_wlr-randr_gammastep --rounds 40
```

### 출력 제어를 Rust 데몬으로 이전 (2026-12-10)

`standalone/outputctl.py`를 `marshmallow-daemon --outputctl`(`output_control.rs`)로 옮겼다.
명령행, JSON 응답, 종료 코드(인자 오류 2, 실패 1), 오류 문구, 잠금·확인·원복 규칙은
그대로다. 관리 세션 판별은 `bridge.py` import 대신 `--auto-lock`과 같은
`managed_ready()`를 쓴다. 제어 센터는 `MARSHMALLOW_DAEMON`(없으면 `marshmallow-daemon`)을
실행한다.

같은 조건(WSL2 headless, 관리 세션 환경 변수 없음), 40라운드 1회의 p50·p95다. 같은 실행의
기준선은 빈 프로세스 0.55 ms, `python3 -B -c pass` 10.8 ms였다.

| 경로 | p50 | p95 |
| --- | --- | --- |
| 이전: `outputctl.py --preview` (앞 표, 3회 범위) | 229–325 ms | — |
| `marshmallow-daemon --outputctl --preview` | 2.47 ms | 2.85 ms |
| `wlr-randr` 단독 | 1.21 ms | 1.40 ms |

남은 약 1.3 ms는 데몬 실행과 `wlr-randr` 하위 프로세스 하나다. 헤드리스 컴포지터와 가짜
관리 세션 소켓으로 미리보기, GUI 확인 KEEP 유지, REVERT·EOF 원복, 오래된 지문 거부,
TTY 없는 적용 거부를 실제 `wlr-randr`로 확인했다. 회전 적용, 다른 백엔드(KWin, Niri,
Hyprland, Wayfire, Labwc)의 실제 도구, 실기기는 확인하지 않았다(단위 테스트의 대역으로만 검증).

### 캡처를 Rust 데몬으로 이전 (2026-12-10)

`capture.py`의 동작(`capture`, `capture-wayland`, `open`, `open-path`, `copy-image`,
`edit-copy`)을 `marshmallow-daemon --capture`(`capture.rs`)로 옮겼다. 인자,
JSON 응답, 종료 코드(취소 0, 거부 1), 오류 문구, 비공개 스테이지 디렉터리·inode 검증·
덮어쓰지 않는 게시 규칙은 그대로다. PNG 편집(회전, 정사각형 자르기, 가리기, 테두리,
미리보기)은 `png` 크레이트(0.18.1, 기본 기능 없음)로 디코드·인코드하며 메타데이터를
남기지 않는다. `CaptureState.qml`은 `MARSHMALLOW_DAEMON`이 있는 독립 세션에서만 데몬을
쓰고, Plasma는 제거 전까지 `capture.py`를 그대로 쓴다.

Portal 캡처(`capture-portal`)도 `capture_portal.rs`로 옮기고 `portal_capture.py`와 그 테스트를
지웠다. `portal_picker.py`의 PyGObject 대신 zbus로 같은 순서를 지킨다: 실행 중인 소유자와
Screenshot version 2 이상 확인(자동 활성화 없음), 제출 전 응답·소유자 변경 구독, 고유
handle_token, boottime 기준 90초 기한, 취소·시간 초과·잘못된 응답 때 자기 요청만 Close.
결과는 단일 로컬 `file:` URI만 받고, Portal 원본은 고정한 inode에서 비공개 스테이지로 복사해
덮어쓰지 않고 게시한다. 사용 가능 여부 점검도 `--capture capture-check`로 옮겼다. 캡처 화면의
다시 확인은 데몬을 바로 실행하고, `bridge.py`의 기능 점검은 Portal 백엔드일 때만 데몬에 묻는다.
`portal_picker.screenshot_available`을 지웠고 `doctor.py`는 Portal 점검에 PyGObject를 요구하지 않는다. 비공개 `dbus-daemon`의 가짜 Portal로 요청 9개, 복사 규칙 8개(대역 도구),
실제 데몬 프로세스 1개를 확인했다. 실제 xdg-desktop-portal 백엔드와 실기기는 확인하지 않았다.

같은 조건(WSL2 headless, 실제 `grim`), 40라운드 1회의 p50·p95다. 같은 실행의 기준선은
빈 프로세스 0.54 ms, `python3 -B -c pass` 10.3 ms였다.

| 경로 | p50 | p95 |
| --- | --- | --- |
| `capture.py capture-wayland full` (Plasma 대체 경로) | 105.6 ms | 111.1 ms |
| `marshmallow-daemon --capture capture-wayland full` | 25.3 ms | 28.8 ms |
| `grim` 단독 | 22.8 ms | 23.9 ms |
| IPC `action screenshot` | 5.5 ms | 7.9 ms |

남은 약 2.5 ms는 데몬 실행, 스테이지 생성, PNG 헤더 검증, fsync와 링크다. 나머지는
`grim`의 몫이라 더 줄이려면 IPC 스크린샷으로 바꿔야 한다. 단위 테스트 34개(대역 도구)와
실제 프로세스 테스트 2개(가짜 `spectacle`에 SIGTERM, 가짜 `grim` 게시)로 확인했다.
실제 `slurp`·`wl-copy`·`xdg-open`, 실기기는 확인하지 않았다.

### 클립보드 감시를 Rust 데몬으로 이전 (2026-12-11)

클립보드 기록을 켰을 때의 감시(`session_extras.py clipboard-watch`)와 복사할 때마다 실행되는
작업(`clipboard_event.py`)을 `marshmallow-daemon --clipboard-watch <분>`과
`--clipboard-event`(`clipboard.rs`)로 옮겼다. 32KiB·2초 제한, `data` 이외 상태를 읽지 않는 규칙,
절전 시간을 포함하는 만료, 정지 신호와 셸 종료 때의 정리는 그대로다. 추가로 데몬이
강제 종료되어도 `wl-paste`가 남지 않는다. `SessionExtras.qml`은 `MARSHMALLOW_DAEMON`이 있는
독립 세션에서만 데몬을 쓰고, Plasma는 제거 전까지 Python을 그대로 쓴다.

WSL2, release 빌드, 680바이트 복사 100회를 두 번 잰 값이다. 감시 쪽은 가짜 `wl-paste`로 20회 쟀다.

| 항목 | Python | 데몬 |
| --- | --- | --- |
| 복사 1회 p50 | 21.6–22.5 ms | 1.0–1.1 ms |
| 복사 1회 p95 | 26.8–33.9 ms | 1.4 ms |
| 감시 시작부터 `ready`까지 p50 | 37.8 ms | 1.4 ms |
| 감시 프로세스 PSS | 12.8 MB | 2.0 MB |

빈 프로세스 실행이 0.62 ms이다. 실제 `wl-paste`, 실제 절전, 실기기는 확인하지 않았다.

### 제어 센터 상태 조회를 Rust 데몬으로 이전 (2026-12-11)

제어 센터가 열려 있을 때 8초마다, 닫혀 있을 때 최대 60초마다 실행되던 `bridge.py status`·`glance`를
`marshmallow-daemon --device-status status|glance [이미 실시간으로 받는 항목...]`(`device_status.rs`)으로
옮겼다. Wi-Fi·블루투스·알림 소유자는 D-Bus로, 밝기는 `/sys`에서 직접 읽어 `nmcli`,
`bluetoothctl`, `busctl`을 실행하지 않는다. 스피커·마이크 음량만 `wpctl`을 쓴다. 항목 이름과 응답
형식은 같고, 읽지 못한 항목은 전과 같이 `null`(마이크는 `available: false`)이다. 커널 백라이트가
없을 때의 `brightnessctl` 재시도는 같은 `/sys`를 읽으므로 뺐다. `DeviceState.qml`은 독립 세션에서만
데몬을 쓰고, Plasma와 쓰기 동작은 `bridge.py`를 그대로 쓴다.

WSL2, release 빌드, 리눅스 파일시스템, 가짜 `wpctl`로 60회씩 두 번 잰 값이다. `nmcli`와
`bluetoothctl`은 없어서 Python 쪽에 이 도구들의 실행 시간이 들어 있지 않다.

| 조회 | Python p50 | 데몬 p50 | Python CPU | 데몬 CPU |
| --- | --- | --- | --- | --- |
| 제어 센터 열림, 실시간 항목 제외 | 145–146 ms | 2.5 ms | 62 ms | 2.3 ms |
| 제어 센터 열림, 전체 | 115–124 ms | 2.7 ms | 77–78 ms | 3.4 ms |
| 닫힘(`glance`) | 134–144 ms | 2.3–2.5 ms | 54–56 ms | 1.9–2.0 ms |

실제 NetworkManager·BlueZ·PipeWire와 실기기에서는 확인하지 않았다.

### 테마 앱 실행에서 Python 단계 제거 (2026-12-11)

"지원 앱에도 테마 사용"을 켜고 Dolphin, Gwenview, Okular, Konsole을 열 때 거치던 `apps/run_app.py`를
빼고 `AppLauncher.qml`이 `앱 -stylesheet 스타일파일`을 바로 실행한다. 이 도우미가 하던 실행 파일·스타일
확인은 `AppLauncher.qml`이 이미 하므로 데몬도 거치지 않으며, Plasma에서도 같은 경로를 쓴다.
`run_app.py`는 사용자가 터미널에서 직접 쓰는 명령으로 남긴다.

앱 시작 전에 추가되던 시간은 WSL2, 리눅스 파일시스템, 100회 두 번 기준으로 p50 15 ms였다(프로세스 실행만 0.4 ms). 실제 Qt 앱과
실기기에서는 확인하지 않았다.

### 셸 도우미를 Rust 데몬으로 이전 (2026-12-11)

독립 세션에서 `BridgeProcess.qml`이 실행하던 Python 명령 중 옮긴 것은 `marshmallow-daemon --helper`가 같은
JSON으로 답한다. 바꿔 실행할 명령은 `BridgeRequestLogic.js`의 `nativeHelpers` 한곳에서 정하므로 호출하는
QML은 그대로다. `MARSHMALLOW_DAEMON`이 없는 Plasma에서는 기존 Python을 쓰고, 독립 세션이라도
컴포지터가 KWin이면 `capabilities`와 `session`만 Python을 쓴다.

옮긴 기능: 저장 공간·폴더별 용량·이동식 장치, 파일 위치·휴지통, 네트워크 주소·경로·연결 확인, 시간 설정,
소리·마이크, 바탕 화면 바로가기, 기능 확인, 잠금·절전·로그아웃·전원, 창 배치 프로필, 녹화 파일 확인,
자동 붙여넣기. 잠금 화면 지원 확인(`--lock-capability`)과 배경 흐림 감시(`--blur-watch`)도 데몬이 맡는다.

WSL2에서 20회 평균(프로세스 시작부터 종료까지, 저장소는 `/mnt/d`):

| 명령 | Python | Rust |
| --- | ---: | ---: |
| `storage` | 67.1 ms | 0.8 ms |
| `storage-breakdown` | 141.6 ms | 98.8 ms |
| `network-addresses` | 69.8 ms | 1.8 ms |
| `time-settings` | 75.9 ms | 11.9 ms |
| `capabilities` | 71.3 ms | 2.7 ms |
| 창 배치 읽기 | 29.6 ms | 0.8 ms |
| 잠금 지원 확인 | 22.8 ms | 1.1 ms |

`capabilities`는 PATH에서 `/mnt/c`를 뺀 값이다. 넣으면 없는 도구를 Windows 폴더까지 찾느라 둘 다 150 ms를 넘었다.
`time-settings`의 Python 값은 독립 세션 환경 변수가 없어 바로 거절한 시간이라 실제 조회보다 짧다.
Python 스크립트를 `/mnt/d`에서 읽어 리눅스 파일시스템보다 불리하다. WSL에는 컴포지터, UDisks, NetworkManager,
PipeWire, 잠금 도구가 없어 실제 잠금·절전·전원·마운트·음량 변경과 흐림 전환은 확인하지 않았다.

### 최근 파일·즐겨찾는 폴더·색 추천을 Rust 데몬으로 이전 (2026-12-11)

독립 세션에서 `recent_files.py`, `favorite_folders.py`, 색 추천(`session_extras.py palette-*`)과 바탕화면 사진
고르기(`portal_picker.py wallpaper`)도 `marshmallow-daemon --helper`가 맡는다. Plasma는 기존 Python을 쓴다.
독립 세션의 이미지 미리보기와 색 추천에는 이제 Pillow가 필요 없다.

추가한 크레이트는 `image`, `roxmltree`, `unicode-normalization`, `caseless`, `flate2`, `ruzstd`다. 1.80.1에서 빌드되는
버전으로 고정했고 릴리스 실행 파일은 10.7 MB에서 12.3 MB로 커졌다.

WSL2에서 20회 평균(프로세스 시작부터 종료까지, 리눅스 파일시스템의 작은 시험 폴더):

| 명령 | Python | Rust |
| --- | ---: | ---: |
| 최근 파일 목록 | 26.1 ms | 1.0 ms |
| 최근 파일 검색 | 26.1 ms | 1.0 ms |
| 즐겨찾는 폴더 검색 | 35.6 ms | 1.1 ms |
| 폴더 확인 | 19.3 ms | 0.7 ms |
| 사진 미리보기(3000×1500 PNG) | 83.0 ms | 33.2 ms |
| 색 추천(2000×3000 JPEG) | 53.9 ms | 25.3 ms |

같은 파일로 두 구현의 결과를 비교했다. 미리보기 사진의 픽셀 차이는 평균 0.51/255 이하다. 추천 색은 축소
방식이 달라 값이 1~3 다를 수 있다. 팔레트 GIF는 Python이 점 단위로 건너뛰며 줄이던 것을 Rust가 섞어 줄여 순서와 색이 더 다르다.
시험하지 않은 범위: 실제 파일 선택 창(가짜 Portal로만 확인), Zenity, 파일 관리자에서 파일 선택, PDF 변환(WSL에 Poppler 없음).

### 시작할 때 도는 도우미와 입력기 연결을 Rust 데몬으로 이전 (2026-12-11)

독립 세션에서 앱 아이콘 목록(`app-icons/originals.py`), 앱 꾸미기 설정 확인(`apps/lab/cli.py`의 `overrides`),
야간 조명 프로그램 확인, 주변 Wi-Fi 검색(`bridge.py wifi-nearby`), 입력기 후보 창 연결(`kimpanel_bridge.py`)을
`marshmallow-daemon`이 맡는다. 앞의 셋은 셸이 시작할 때마다 돌던 것이고, 입력기 연결은 켜 둔 동안 계속 떠 있다.
꾸민 앱이 하나라도 있으면 설정 확인은 기존 Python으로 넘긴다. Plasma는 기존 Python을 쓴다. 새 크레이트는 없으며
릴리스 실행 파일은 12.3 MB에서 13.0 MB가 됐다.

WSL2, 리눅스 파일시스템, PATH에서 `/mnt/c`를 뺀 20회 평균(프로세스 시작부터 종료까지):

| 명령 | Python | Rust |
| --- | ---: | ---: |
| 앱 아이콘 목록 | 65.4 ms | 2.7 ms |
| 앱 꾸미기 설정 확인(꾸민 앱 없음) | 96.9 ms | 1.0 ms |
| 야간 조명 프로그램 확인 | 30.3 ms | 1.0 ms |

입력기 연결은 가짜 Fcitx5와 별도 세션 버스에서 3회 쟀다:

| 항목 | Python | Rust |
| --- | ---: | ---: |
| 준비까지 | 48~55 ms | 4~5 ms |
| 후보 하나가 셸에 닿기까지(중앙값) | 0.42 ms | 0.26 ms |
| 켜 둔 동안 메모리(PSS) | 16.2 MB | 6.5 MB |

아이콘·Wi-Fi·설정 확인의 결과를 165가지 입력으로 비교했다. 다른 것은 셸이 애초에 거부하는 `../bin/sh` 형태의
프로그램 이름 하나뿐이다. 실제 Fcitx5, 실제 무선 장치, 실제 Quickshell에서는 확인하지 않았다.

### 시작 앱과 기본 앱 설정을 Rust 데몬으로 이전 (2026-12-11)

독립 세션에서 `bridge.py`의 `startup-apps`, `startup-apps-run`, `default-app`, `set-default-app`을
`marshmallow-daemon --helper`로 옮겼다. Rust가 앱 목록과 검사를 맡고, GLib의 `gio launch`로 앱을 실행하고 `gio mime`으로 기본 앱을 저장했다. Plasma는 기존 Python을 유지했다.

WSL2, 리눅스 파일시스템, 20회 평균(시험용 앱 80여 개):

| 명령 | Python | Rust |
| --- | ---: | ---: |
| 시작 앱 목록 | 72.6 ms | 1.4 ms |
| 로그인 때 시작 앱 확인(이미 실행한 뒤) | 42.9 ms | 0.8 ms |
| 기본 앱 확인 | 67.9 ms | 16.2 ms |

무작위로 만든 앱 파일과 설정 등 1,411가지를 Python·GLib 결과와 비교했다. 시작 앱 목록은 모두 같았다.
다른 것은 27가지다.

- 사용자 폴더의 앱 파일이 깨졌고 시스템 폴더에 같은 앱이 있으면, 그 앱을 기본 앱으로 정하지 못하고 오류를 보인다.
- 기본 브라우저가 주소를 받지 못하는 앱이고 다른 설정 파일에도 기본값이 있으면, 현재 기본 앱이 다르게 보일 수 있다.
- 없는 설정 경로의 오류 문구가 다르다.

당시에는 D-Bus 활성화 대신 앱 파일의 `Exec`를 실행했고, `%k`와 `GIO_LAUNCHED_DESKTOP_FILE`은 전달되지 않았다.
실제 로그인과 실제 앱에서는 확인하지 않았다.

### 관리형 로그인에서 D-Bus 앱 자동 시작

현재 [선택형 자동 시작 앱](SESSION-PROFILES.ko.md#선택형-자동-시작-앱)은 `DBusActivatable=true`인 앱에
Rust 데몬이 직접 `Activate`를 요청한다. 일반 앱은 계속 `gio launch`를 사용한다.
셸의 60초 제한을 고려해 전체 50초 중 남은 시간을 남은 앱 수로 나눈다. 한 앱의 응답은 최대 10초까지 기다린다.
위 표는 전환 당시의 측정값이며 D-Bus 앱의 실행 시간이나 실제 창이 뜨기까지의 시간은 아니다.

### 세션 진단을 Rust 데몬으로 이전 (2026-12-11)

독립 세션의 연결 상태 점검(`standalone/session_diagnostics.py --bridge`)을 `marshmallow-daemon --helper diagnostics`가 맡는다.
`busctl`을 여러 번 실행하는 대신 세션 버스에 직접 묻는다. WSL2의 시험용 세션 버스에서 20회 평균 55.4 ms가 3.3 ms로 줄었다.
가짜 Fcitx5·Portal·관리 소켓으로 만든 30가지 상태에서 Python과 결과가 모두 같았다. 실제 세션에서는 확인하지 않았다.

Rust 입력기 연결(`--kimpanel`)을 외부 프로그램으로 표시하던 문제는 Python 진단에서도 고쳤다.
