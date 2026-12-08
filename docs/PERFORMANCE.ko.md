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
- 화면/배율/예약 크기 변경 또는 창 숨김은 해당 측정을 무효화한다. 측정 실패나 샘플 없음은 정상 측정으로 간주하지 않는다.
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

- 기록된 표시 환경 및 모션 메타데이터가 다르거나 핵심 정보가 누락되면 비교를 거부한다. 도구에서 기록하지 않는 설정과 장비 상태는 실험자가 동일하게 유지해야 한다.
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


## 21차: 공통 목록의 순차 갱신과 앱 보관함 캐시, 네이티브 색상 계산

- 공통 ListSync: 삭제 인덱스를 역순으로 기록하고 살아남은 행이 다음
  목록의 부분수열이면 선형 순회로 삽입 계획을 만든다. 초기 목록/전체
  교체/기존 순서를 유지하는 갱신에 LIS와 항목별 indexOf/splice 모사가
  필요 없다. 실제 행 이동이 필요한 경우 기존 LIS 경로를 유지한다.
  모델 행 객체, 역할 갱신 및 최소 이동 계약은 그대로다.
- 앱 보관함: 빈 검색은 순위 복구 없이 알파벳순 인덱스와 분류만 사용한다.
  화면의 9개 고정 분류만 별도 지연 캐시에 보관하여 타이핑의 16개 LRU가
  이를 밀어내지 않는다. 새 카탈로그에는 두 캐시 모두 재생성한다.
- 네이티브 앱: 접근성 팔레트와 장식 불투명도 계산 내의 동일 RGB
  휘도 변환을 한 번만 수행한다. 계산을 벗어나는 전역 캐시는 없고
  명암비 비교, 색상 보정 후보 및 탐색 순서는 그대로 유지한다.

합성 V8 목록 계획 벤치마크(20,000개의 문자열 키, 양쪽 워밍업 후 7회
교차 실행 중앙값, Date.now 밀리초 단위):

| 시나리오 | 기준(ms) | 변경(ms) | 배율 |
|---|---:|---:|---:|
| initial | 16 | 3 | 5.33 |
| ordered half surviving | 77 | 4 | 19.25 |
| replacement | 18 | 4 | 4.50 |

4개 키의 모든 순서 있는 부분집합 조합 4,225개에서 결과/최소 이동을
검사했다. 초기 및 순서 유지 목록의 10,000개 키에 대한 회귀 게이트,
앱 보관함 캐시 퇴출 회귀 게이트는 변경 전에 실패하고 변경 후 통과했다.
동일 합성 1,500개 앱의 검색/분류/복구 80개 조합은 원본과 결과가 같다.
Python 3.13의 추출한 원본/수정 함수에서 400개 팔레트와 1,200개
불투명도 결과가 정확히 일치했다(5회 중앙값 580.72 → 479.83ms).
이는 순수 연산 측정이며 Qt 모델 적용, 실제 페이지 표시, 로그인 또는
전체 애플리케이션 로딩 속도를 뜻하지 않는다.

```sh
node --test tests/test_list_sync.js tests/test_launcher_logic.js
python3 -B -m unittest apps.native.tests.test_core
python3 -B tests/shell_components.py --require-runtime --suite list_sync --suite launcher --suite launcher_search
```

직접 Git clone은 DNS 오류로 실패했으며 이 환경에는 Quickshell,
PySide6, KWin 런타임이 없어 전체 테스트 및 시작/페이지 지연 비교는
실행하지 못했다. 실제 런타임은 CI 및 동일 기기 비교 harness로 확인하며
전체 100배 목표는 미검증이다.

### 이름 복구의 상위 5개 제한

동일 순위에서 인덱스 순서를 유지하며 후보를 최대 5개만 보관하고,
최상위 순위가 5개 채워지면 탐색을 종료한다. 2,000개 합성 앱에서
검색/이름 복구/한글 복구 180개 조합이 기존과 일치했다.
동일 이름 20,000개 합성 앱의 이름 복구 100회 실행 중앙값은
293 → 1ms 미만 (V8, 5회)이며 실제 앱 로딩 수치가 아니다.

### 독립 세션 창 전환

창 순환 선택에서 두 필터 배열과 추가 활성 창 탐색을 제거한다.
현재 출력의 다음 창이 확정되면 즉시 반환하며, 없으면 기존 전역 순환을
유지한다. 337041개 조합에서 원본과 동일한 객체를 반환했다.
10,000개 합성 창의 첫 활성 창 다음 선택은 appId 접근 10,000 → 2회.
20,000개 창에서 1,000회 선택의 V8 중앙값 956 → 1ms 미만
(5회, 밀리초 해상도). 실제 화면 전환 지연은 별도 측정이 필요하다.

### 누락된 직접 아이콘 경로

한 번의 아이콘 스캔에서 존재하지 않는 직접 경로를 중복 조회하지 않는다.
다음 스캔에서는 새로 설치된 아이콘을 다시 확인한다. 로컬 임시 파일을
사용한 추출 루프 측정에서 누락 경로 20,000회 및 정상 경로 1회의
파일 검사 횟수는 20,001 → 2회, 7회 중앙값은 86.21 → 1.18ms였다.
전체 아이콘 스캔이나 UI 초기화 측정은 아니다.

### 키보드 배열 복구

정확한 배열 복구 후보 5개가 확보되면 종료하고, 배열 후보가 있으면
표시되지 않는 오타 후보 계산을 생략한다. 5600개 합성 비교 결과 동일.
1,000개 동일 이름에서 keyboardName 접근 1,000 → 5회.
20,000개 동일 이름의 100회 복구 V8 중앙값 315 → 1ms 미만
(5회, 밀리초 해상도). 실제 UI 로딩 측정은 아니다.

### 앱 보관함 실행 관리자 지연 생성

공용 실행 관리자가 제공되면 페이지의 중복 AppLauncher 및 하위 통신
컴포넌트를 생성하지 않는다. 공용 관리자가 없는 경우 동기 Loader로
기존 대체 경로를 제공하며, 생성된 대체 관리자는 페이지가 닫힐 때까지
유지해 진행 중인 요청을 중단하지 않는다. QML 회귀 테스트를 추가했으나
실제 런타임 실행 및 페이지 지연 시간 측정은 아직 필요하다.

### 시작 전 Python 버전 확인

내장 sys만 필요한 버전 검사에 -S를 사용하여 site 및 .pth 초기화를
생략한다. 실제 앱 및 도우미 실행 옵션은 변경하지 않는다. 로컬 Python
프로세스 30회씩의 중앙값은 675.95 → 8.19ms였으나, 환경별 site 설정에
크게 의존하며 전체 셸 시작 시간은 아니다. 회귀 테스트를 추가했다.

### 셰이더 무결성 검증 프로세스

셰이더별 원본·바이너리 SHA-256을 한 프로세스로 계산한다. 기존 스탬프
형식과 변경 파일 거부 정책은 유지한다. 4개 준비된 셰이더의 해시 실행은
8 → 4회. 임시 파일 기반 추출 셸 루프 21회 교차 측정 중앙값은
18.889 → 11.500ms. 실제 GPU 또는 전체 셸 시작 측정은 아니다.

### 기기 상태 응답 정규화

읽기·쓰기 응답의 Qt/JS 경계 정규화를 한 번만 수행하고 동일한 복사본을
검증과 저장에 사용한다. 전체 읽기 2회 → 1회, scoped 응답 3회 → 1회,
부분 쓰기 최대 3회 → 1회. 공개 검증 함수의 복사 동작은 유지한다.
Qt 런타임 및 시간 측정은 미실행이다.

### 간소화 그래픽의 그림자 초기화

처음부터 simple 품질인 경우 SurfaceShadow의 내부 렌더러를 생성하지
않는다. 품질을 높이면 기존 렌더러를 생성하고 이후 품질 전환에서는
캐시를 유지한다. 래스터 경로의 Canvas·Timer 2개·Scale·Connections
생성을 지연한다. 실제 GPU 메모리 및 시작 시간은 아직 측정하지 않았다.

### 누적 변경 검증 (11개 커밋 기준)

검증 대상: 6ed697ed50c23e92d3769f71e6772f03e5db17b8. GitHub에서 해당 revision의 실제 JS 소스와
테스트를 읽어 V8 호환 테스트 대역으로 실행했다. Node vm/assert/test
대역을 사용하므로 정식 Node 테스트 실행과 동일하다고 간주하지 않는다.
LauncherLogic 50개, ListSync 5개, StandaloneLogic 78개 통과.
ListSync의 vm 계측 테스트 2개는 별도 Array 계측으로 확인했다:
10,000개 초기/순차/교체 계획에서 indexOf/splice 호출 0회,
4,096개 희소 변경 3종에서 indexOf 1/2/0회, 각각 단일 편집.
GitHub Actions 6개는 조회 당시 queued/pending 상태였다.
실제 Qt/Wayland 통합 검증과 전체 시작/페이지 비교는 미실행이다.
전체 100배 목표는 기존 benchmark_shell_latency.py의 동일 조건
P50/P95 결과로만 평가하며, 개별 배율을 곱하거나 합산하지 않는다.

### 전체 지연 비교 목표 판정

비교 도구는 기본 100배 목표에 대해 모든 측정 항목의 P50/P95를
개별 판정한다. --target-speedup으로 목표를 변경할 수 있으며
--require-target 사용 시 측정 실패는 종료 코드 1, 정상 측정이지만
목표 미달은 2, 성공은 0이다. 반올림된 표시 배율은 판정에 사용하지
않는다. 측정 범위는 기존 pageState/IPC 계약이며 첫 픽셀이나 로그인
완료를 보장하지 않는다. 실제 런타임 측정은 아직 수행하지 못했다.

### 재질 페인트의 색상 재사용

니트, 기포, 스티치의 반복 루프에서 동일한 색상 변환을 페인트당
한 번 수행한다. V8 Canvas 대역으로 크기/명암/재질/효과 216개 조합의
그리기 명령과 인자 일치를 확인했다. 실제 Qt 픽셀 및 시간 측정은 미실행이다.

### 아이콘 디렉터리 파일명 분리

DirEntry의 단일 파일명에서 마지막 확장자를 문자열로 분리하여
이미 등록되었거나 지원하지 않는 파일의 Path 객체 생성을 제거한다.
기존 확장자 우선순위, 숨김 파일, 유니코드 및 symlink fallback 유지.
임시 디렉터리 20,000개 아이콘과 특수 이름을 포함한 추출 collect 함수
7회 교차 실행 중앙값: 신규 인덱스 226.68 → 156.38ms (1.45배),
이미 등록된 키 72.46 → 10.72ms (6.76배). 20,009개 결과 일치.
전체 앱 초기화 측정 또는 정식 전체 테스트 실행은 아니다.

### ASCII 앱 카탈로그 초기 구축

정규화된 이름/검색 메타데이터가 ASCII인 경우 한글 자모 분해·키보드
배열·오타용 음절 인덱싱을 생략한다. 한글이 포함된 검색 메타데이터는
이름이 ASCII여도 기존 처리를 유지한다. 2,000개 혼합 항목의 인덱스
전체 및 검색 60조합 일치. 20,000개 ASCII 합성 앱의 V8 교차 7회
중앙값 271 → 104ms (2.61배). 실제 페이지 지연 측정은 아니다.
이전 head f9b25b8316d56736962f72e809ac11643b0c3639의 CI 7개 중 6개 통과,
네이티브 패키지 검사 실패는 기준 버전과 동일한 폴더 검색 테스트의
sibling import 오류였다. 테스트 경로 수정 후 CI 재검증 필요.

### 영문 오타 복구 상위 후보 포화 시 비교 생략

전체 이름 오타 후보 5개가 확보되면 추가 오타 비교를 생략한다.
단어 후보도 해당 tier가 포화되면 비교하지 않으며 우선순위가 높은
키보드 배열 복구는 계속 탐색한다. 합성 검색 2700개 결과 일치.
20,000개 동일 이름에서 oneTypo 호출 20,000 → 5회.
50회 복구의 V8 교차 7회 중앙값 800 → 66ms.
실제 페이지 로딩 실측은 아니다.

### 앱 보관함 파일 요청 객체 지연 생성

최근 파일/휴지통 BridgeProcess는 최초 실제 요청 시에만 생성한다.
일반 앱 탐색에서는 2개 BridgeProcess, 2개 Process, 2개 collector,
6개 타이머를 초기화하지 않는다. 요청 후에는 페이지 수명 동안 유지하여
이전 응답 검증 및 중복 실행 차단 정책을 유지한다. 기존 QML 요청 회귀
테스트를 새 생성 시점에 맞추고 초기 미생성 테스트를 추가했다.
실제 Qt 실행/시간 측정은 아직 필요하다.

### 모션 설정의 접힌 세부 조절 초기화

세부 조절을 처음 열기 전에는 17개 ControlGroup과 내부 슬라이더를
생성하지 않는다. 카탈로그에는 161개 숫자 정의가 있으며 실제 생성
슬라이더 수는 트랙/키프레임 조건에 따라 다르다. 최초 열기 이후
접기/다시 열기에서는 기존 그룹을 유지해 저장 대기 및 조절 상태를
보존한다. 최초 미생성 및 재열기 객체 동일성 회귀 테스트를 추가했다.
실제 Qt 실행/페이지 지연 측정은 아직 필요하다.

### 작은 화면의 모션 미리보기 초기화

좁은 화면에서는 최초 미리보기 표시 전까지 MotionPreview 전체를
생성하지 않는다. 넓은 화면은 기존 즉시 표시를 유지한다. 최초 생성
이후에는 모드와 비교 상태를 보존하고 숨김 시 기존 reset 경로를 사용한다.
미리보기 미생성, 재개방 객체 동일성 및 넓은 화면 즉시 생성 회귀 테스트
2개를 추가했다. 실제 Qt 실행/페이지 시간 및 메모리는 미측정이다.

### 테마 색상 변환 및 명암비 계산

256개 가능한 sRGB 채널 변환만 지연 캐시하고, readable의 동일 배경
휘도는 한 번 계산하며 후보 휘도도 후보당 한 번 계산한다. 기존 WCAG
공식, 색상 반올림, 후보 탐색 순서 및 최소 대비는 변경하지 않는다.
V8에서 채널 비교 1,024건과 일반/강조/사용자 색상 팔레트 360개 결과
정확히 일치. paletteCache를 우회한 계산 및 상호작용 색상 계산의
5회 교차 중앙값은 1,412 → 1,148ms (1.23배). 캐시 미스 경로 합성
측정이며 실제 설정 화면 표시 시간은 아니다. 전체 CI 재검증 필요.

### 공통 모션 시간표 및 변경 서명 공유

Config의 기존 6개 채널별 레시피에 시간표와 JSON 변경 서명을 함께
공유한다. 외부/레거시 테마는 기존 사용자 정의 duration 계약을 유지한다.
V8에서 기존 MotionStyle 시간 계산 및 서명과 864개 조합 정확히 일치.
12,000개 합성 소비자에서 7회 교차 중앙값 142 → 1ms (142배, 1ms
타이머 해상도 기준). 기존 공유 레시피에 대한 시간표/서명 계산만 측정한
결과이며 실제 QML 객체 생성 또는 첫 프레임 측정은 아니다.
공유 객체 및 설정 변경/레거시 회귀 테스트 추가. 최신 CI 미확인.

### 공통 표면 색상 공유

Config의 팔레트/부위별 재질/투명도 바인딩에서 최대 5개 부위의
색상을 계산하고 동일 재질의 색상도 공유한다. 기존 surfaceColor
계약(미지정·미등록 부위 fallback, blur 및 투명도 포함)을 유지한다.
실제 소스에서 추출한 함수와 Qt.rgba 대역으로 4,320개 조합 일치.
30,000회 합성 조회의 V8 7회 교차 중앙값 97 → 3ms (32.33배).
실제 QML 렌더링 시간은 아니다. 설정 변경 회귀 테스트 추가.
최신 CI 및 실제 화면 로딩 실측 미확인.

### 위젯 공간 배치 단일 순회

기존의 반복 prefix pack 대신 oversized 제외 후 첫 용량 초과에서
배치를 종료하고 Set으로 누락 순서를 유지한다. 최대 O(n²) 재배치에서
O(n) 순회로 변경한다. V8에서 878,895개 조합의 전체 결과 일치.
4,000개 합성 카드의 제한 공간에서 높이 조회 8,005,999 → 3회,
7회 교차 중앙값 264 → 1ms 미만(타이머 해상도). 실제 카탈로그
11개 카드, 400px/2열의 합성 배치 30,000회 중앙값 304 → 51ms.
실제 화면 레이아웃/프레임 시간은 미측정이며 신규 CI 재검증 필요.

### 24차 독립 성능 개선 묶음

- 최근 파일 보기: 빈 검색에서 정규화 생략, 이름/폴더 정렬 키를 행당 한 번 계산. 2,000개 합성 파일 50회 정렬 중앙값 854 → 195ms (4.38배), 288개 결과 조합 일치.
- 할 일 일괄 재개 확인: 반복 선형 검색을 미완료 ID Set 조회로 변경. 8,000개 합성 항목 3회 중앙값 2,375 → 4ms (593.75배), 3,840개 결과 조합 일치. ID 타입 및 NaN의 엄격 비교 유지. 측정 후 희소 배열 호환을 위해 forEach 적용.
- 색상 대비: RGB 파싱과 전경 휘도 반복 제거. 100개 배경 1,000회 중앙값 351 → 141ms (2.49배), 729개 결과 조합 일치.
- 위 수치는 V8 합성 교차 5회 중앙값이며 실제 페이지 로딩/Qt 시간은 아니다.
- 통합 점검: 작업 시작 시 main 883e71e6 대비 344개 커밋 뒤처짐, 기존 PR 변경 35개 파일 중 양쪽 변경 21개. 일부 최적화가 main에도 별도로 적용되어 있어 충돌 해결 시 최신 코드 보존 필요. 이번에는 main 변경이나 병합 없이 독립 변경만 추가했다.

### 최신 main 통합

main `883e71e6` 기준 최신 기능을 보존하며 성능 브랜치를 통합한다. 네이티브 휘도 캐시, sRGB 변환표, 아이콘 확장자 처리, 폴더 테스트 import 수정 등 main의 동등하거나 더 완전한 구현을 채택했다. 최근 파일 정렬은 최신 자연수 정렬을 유지한 채 키를 한 번만 분리하도록 재적용했다. 위 개별 측정값은 당시 코드의 합성 결과이며 통합 후 전체 시간과 동일하지 않다. 실제 Qt/Wayland 런타임 검증은 별도로 필요하다.

### 26차 통합 후 추가 성능 개선

- 최근 파일 자연수 정렬: 숫자 선행 0 제거까지 키에 저장하며 같은 문자열의 키를 한 번만 생성. 2,000개 합성 파일 50회 폴더 정렬 938 → 701ms (1.34배), 240개 조합 일치.
- 오디오 앱별 표시 이름: 실제 노드 객체별 공유 Map, 이름 및 미디어 제목 중복 그룹을 한 번 구성. 1,000개 합성 스트림 전체 이름 3회 조회 3,064 → 7ms (437.71배), 4,200개 비교 일치. 실제 스트림 수는 보통 훨씬 적고 Qt UI 시간은 미측정.
- 테마 강조색 탐색: 고정 배경 휘도와 후보 휘도 재사용, 후보 의존 두 배경은 매번 검증. 360개 합성 팔레트 575 → 376ms (1.53배), 전체 결과 일치. 5회 교차 중앙값 V8 함수 측정이며 화면 전체 시간은 아니다.
