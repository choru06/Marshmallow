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


## 앱 보관함 재개방 및 선택적 Python 모듈 로딩

앱 카탈로그 세대마다 최근 앱 ID 인덱스를 필요할 때 한 번만 만들고,
랭킹 배열의 표시용 앱 목록을 최대 16개까지 재사용한다. 앱 설치·삭제·이름 변경 시
카탈로그와 함께 폐기한다. 검색어 LRU와 빈 검색(카테고리 탐색) LRU는 각각 16개로
분리하여 연속 검색이 기본 앱 목록을 밀어내지 않게 한다. 빈 검색의 기존 알파벳
순서, 카테고리 및 tier 3을 보존한다. 최근 앱 기록을 끄면 조회하지 않는다.
실험실의 시작 시 overrides 조회는 저장된 아이콘/프로필이 없으면 SVG 렌더러 및
테마 어댑터를 import하지 않는다. 저장된 파일의 해시·SVG 검증과 프로필 검증은 유지한다.

```sh
node --test tests/test_launcher_logic.js
node tests/benchmark_launcher_reopen.js
python3 -B tests/test_app_lab.py
python3 -B tests/shell_components.py --require-runtime --suite launcher --suite launcher_search --suite app_icon_refresh
```

벤치마크는 5,000개 앱, 최근 앱 8개, 캐시 적중 재개방 모델 준비 비용만 비교한다.
새 카탈로그 생성, Qt 객체 생성, 이미지 I/O, 첫 페인트 및 Wayland 시작은 포함하지 않는다.
전체 로딩 100배 목표는 실제 동일 조건 비교 및 실기기 확인 전에는 달성으로 판정하지 않는다.


## 초기 App Lab 전송 객체 지연 생성

공유 AppLabState(preloadApps:false)의 전송 Scope·Process·수집기·타이머와
루트 AppLauncher의 프로필 전송 객체는 최초 명시적 요청까지 생성하지 않는다.
일반 앱 실행은 프로필 요청 플래그를 건드리지 않는다. 프로필 요청을 큐에 넣은 뒤
Loader를 활성화하고, 최초 실행 이후에는 전송 객체를 유지한다. 다중 출력의 공유 큐,
실행 예약, 시간 초과·늦은 EOF 복구와 요청 소유권을 보존한다.
셸과 독립 컴포넌트의 기존 preloadApps:true 정책은 유지한다.
초기 두 전송 인스턴스 및 그 자식 객체 생성을 생략하는 구조적 개선이며,
실제 시작 시간 및 첫 App Lab 진입 비용은 Qt 실측이 필요하다.

```sh
node --test tests/test_profile_launch_queue.js tests/test_app_lab_transport.js
python3 -B tests/shell_components.py --require-runtime --suite app_lab --suite shared_profile_launcher --suite lab_integration
```


## 네이티브 앱 시작 — 중복 테마 계산 제거

계산기·갤러리·메모·작업 관리자·파일 관리자의 CLI는 초기 shell_preferences로
호스트를 생성한 뒤 감시기를 연결하면서 설정을 다시 읽는다. 두 번째 엄격한 읽기는
유지하여 설정의 원자적 교체를 놓치지 않되, 동일한 설정 및 CLI override인 경우
이미 계산된 스냅샷(색상·대비·모션·글꼴·재질)을 그대로 사용한다. 이후 감시기 및
주기적 갱신은 기존처럼 스냅샷을 계산한다. 배터리 절전 그래픽 정책이 명시적으로
켜진 경우에만 sysfs 전원 조회를 수행한다. 색상 대비 복구에서는 스냅샷당 최대
512개 색의 휘도를 재사용하며 기존 반올림, 대비 임계값 및 첫 유효 단계는 그대로다.

```sh
python3 -B -m unittest discover -s apps/native/tests -p test_core.py -v
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -B -m unittest apps.native.tests.test_qml.QmlTests.test_follow_shell_reuses_identical_initial_snapshot_but_not_changed_settings apps.native.tests.test_qml.QmlTests.test_battery_probe_is_only_needed_for_opt_in_graphics_policy -v
```

로컬 Python 합성 검사: 임의 색 1,024개 팔레트(라이트/다크 × 4.5/7 대비)에서
기존과 동일한 복구 결과를 확인했다. 5회 교차 실행 중앙값 1.866→1.550초(약 1.20배).
이는 대비 복구 함수의 CPU 시간뿐이며 네이티브 앱 시작/첫 페인트의 실측은 아니다.
Qt 런타임이 없는 환경에서는 위 QML 회귀와 전체 로딩 100배 목표를 검증하지 못했다.


## 네이티브 파일 관리자 — 스냅샷 뷰 인덱스

스캔으로 얻은 폴더 스냅샷은 그대로 유지한다. 기본 이름순 첫 진입은 추가 인덱싱을
하지 않고, 최초 검색/다른 정렬에서 이름의 NFC·casefold 키를 만들며 정렬별 순서는
한 번씩만 구축한다. 최근 8개 필터/정렬 결과를 스냅샷 단위로 캐시한다. 탭 복제는
스냅샷과 뷰 인덱스를 공유하되 새로고침·이동으로 스냅샷이 교체되면 새 인덱스를
생성한다. 반환 리스트는 매번 복사하며 행의 정확한 경로, 원래 이름, 숨김 여부 및
기존 파일 열기/미리보기의 신원 검증은 변경하지 않는다.

합성 5,000개 행에서 72개 검색·숨김·정렬 조합의 순서와 행 객체 동일성을 확인.
5회 교차 측정의 반복 뷰 전환 중앙값은 2.4524ms → 0.00849ms(약 289배),
빈 캐시에서 10개 연속 검색은 13.377ms → 9.220ms(약 1.45배).
이는 Python 뷰 처리만 측정한 값이며 디스크 스캔, Qt 모델 변환 및 실제 UI 렌더링은
포함하지 않는다. 정렬 인덱스와 캐시는 최대 3개 정렬/8개 뷰, 탭당 5,000개 행 한도.

```sh
python3 -B -m unittest discover -s apps/native/tests -p test_files.py -v
python3 -B -m unittest discover -s apps/native/tests -p test_files_tabs.py -v
```


## 공용 ListModel 초기 구성 및 끝 추가 경로

ListSync.keyedPatch는 기존 행이 목표 순서의 접두사인 경우(빈 모델 포함),
최장 증가 부분 수열(LIS) 및 반복적인 앵커 탐색/배열 삽입 없이 끝에 추가한다.
삭제 이후 남은 행이 접두사인 경우에도 적용한다. 중복 제거 및 기존 행의
정체성, 삭제/삽입/이동의 최소 개수와 일반 재정렬 경로는 유지한다.
창 목록, 독, 알림 및 최근 파일 목록의 공용 처리 개선이다.
4개 키의 모든 순서 있는 부분집합 4,225쌍에서 최종 순서, 행 정체성 및
작업 종류별 개수가 기존과 동일함을 V8에서 확인했다.
5,000개 키의 합성 패치 생성 7회 교차 측정 중앙값: 빈 모델 2.060→0.575ms,
2,500개 행 뒤 추가 11.200→0.555ms.
Qt ListModel 적용 및 실제 첫 페인트 시간은 포함하지 않는다.

```sh
node --test tests/test_list_sync.js
```


## 앱 카탈로그 최초 생성 — 한글 처리 빠른 경로

초성 추출은 지원되는 한글 초성·완성형이 없으면 문자 순회를 생략한다.
두벌식 변환은 NFKC 정규화 이후 지원되는 한글 범위를 검사하여 호환/반각 자모,
혼합 문자열 및 기존 변환 의미를 유지한다. 설정 및 파일 위치의 고정 검색 인덱스는
최초 비어 있지 않은 검색에 필요할 때 구축하여 이후 재사용한다. 빈 검색의 탐색
목록은 기존대로 반환한다.

V8에서 전체 유니코드 코드포인트 1,114,112개의 단일 문자 입력에 대해 기존과
새 초성 및 두벌식 변환 결과 일치를 확인했다. 혼합 언어 5,000개 합성 앱의 전체
인덱스 및 36개 검색/카테고리 조합도 일치했다. 7회 교차 측정(회당 12번 생성)
중앙값은 74.917ms → 47.917ms(약 1.56배)였다. 이는 JS 인덱스 구성에
한정되며 Qt 첫 화면/전체 세션 시작 시간은 포함하지 않는다.

```sh
node --test tests/test_launcher_logic.js
```


## 원본 앱 아이콘 스캔 및 실측 목표 판정

디렉터리 엔트리의 단일 파일명에서 지원 확장자와 stem을 바로 추출하여
선택되지 않을 후보의 Path 객체 생성을 제거한다. 우선순위, 대소문자,
숨김 파일, 심볼릭 링크, 깨진 파일 대체 및 URI 생성 검증은 유지한다.
Python 로컬 파일시스템에서 10,004개 이상의 실제 임시 파일/링크로
기존과 동일한 순서 및 결과를 확인했고, 무작위·경계 파일명 10,011개에서
pathlib 기반 기존 분류와 일치했다. 7회 교차 측정(회당 5번) 중앙값:
빈 인덱스 83.595→49.342ms(1.69배), 기존 5,000개 키가 있는 하위
폴더 38.697→7.376ms(5.25배). OS 파일 캐시가 온 상태이며 전체 앱 시작이나
Qt 렌더링 비용이 아니다.

기존 가상 KWin 실측 비교 도구에 선택적 목표 판정을 추가했다.

```sh
python3 -B tests/benchmark_shell_latency.py --baseline /path/to/base \
    --candidate /path/to/candidate --runs 5 --repeats 10 --target-speedup 100
```

두 깨끗한 체크아웃과 Quickshell/KWin 런타임이 필요하다.
9개 IPC 준비 지표(시작 1개, 첫/반복 페이지 각각 4개)의 p50/p95
총 18개 검사를 모두 만족해야 goal.met=true다. 반올림 전 시간 비율을
사용한다. 종료 코드는 0=측정 완료 및 목표 충족, 1=측정 불완전,
2=측정 완료했으나 목표 미달이다(목표 옵션이 없으면 기존 0/1 동작 유지).
최악 지표 및 미달 목록을 보고서에 포함한다. IPC 준비 시간은 물리 장치의
부팅·첫 프레임 present 및 독립 세션/네이티브 앱 시작과 다르다.

```sh
python3 -B tests/test_app_icons.py
python3 -B tests/test_shell_latency.py
```


## 공유 기기 상태 응답의 중복 정규화 제거

DeviceState는 브리지 응답 및 네이티브 변경 응답을 한 번만 plainSnapshot으로
정규화하고 그 동일한 분리된 데이터를 검증 및 게시한다. 외부 QVariant 입력을 위한
기존 검증 함수는 정규화를 유지한다. 전체/간략/부분 응답의 필드 검증, 변경 소유권,
오래된 응답 거부, 지연 갱신 및 기존 값 보존 정책은 유지한다.
V8에서 실제 QML 함수 본문을 추출한 비교(장치/Qt 스텁)로 156개 결과/상태
비교가 일치했다. 합성 블루투스 300행, Wi-Fi 300행, 오디오 30행을 포함한
전체 응답 7회 교차 측정(회당 200회) 중앙값 0.535→0.390ms
(약 1.37배). Qt 바인딩, 프로세스 통신 및 렌더링은 포함하지 않는다.

```sh
python3 -B tests/test_device_state.py
```


## Plasma 호환 세션의 시작 기능 조회 병렬화

셸 시작 시 kglobalaccel 단축키 조회와 KWin 스크립팅 기능 확인을 두 작업으로
동시에 수행한다. 둘 다 기존 읽기 전용 조회 및 개별 타임아웃을 유지한다.
서비스 미준비(pending), 유효하지 않은 응답 및 기능 미지원의 구분과 pending
순서는 기존과 동일하다. 독립 세션의 권한/잠금 판정은 변경하지 않는다.

로컬 Python에서 동일한 분기/예외 처리의 15개 조합과 두 작업이 동시에 실행돼야
통과하는 barrier 검사를 확인했다. 각 조회에 40ms 모의 지연을 넣은 7회 교차
측정의 중앙값은 80.286→41.375ms(약 1.94배)였다. 실제 D-Bus 또는 전체
셸 로딩 시간이 아닌 제어된 대기 시간 비교이며 두 서비스가 빠르게 응답하면
스레드 생성 오버헤드가 발생할 수 있다.

```sh
python3 -B tests/test_bridge_protocol.py
```


## 네이티브 재질 효과 대비 계산

material_opacity는 흑/백 오버레이의 합성 RGB 채널을 기존과 같은 방식으로
반올림한 뒤, 휘도를 직접 계산한다. 매 단계에서 임시 16진수 색 문자열을 만들고
정규식 검증 및 정수 변환하는 비용을 제거한다. 글자색 휘도는 호출당 최대 32개만
재사용한다. 기존 4.5 대비 기준, 검색 순서 및 첫 유효 투명도는 유지하며 정상
범위를 벗어난 입력은 이전 계산 경로를 유지한다.

로컬 Python에서 기존 함수와 직접 RGB 계산의 2,048개 무작위 색상/투명도 조합
출력 일치를 확인했다. 7회 교차 측정 중앙값은 0.411→0.212초(약 1.94배).
이는 재질 계산 함수의 합성 작업량이며 실제 앱 초기 로딩이나 GPU 렌더링은 아니다.

```sh
python3 -B -m unittest discover -s apps/native/tests -p test_core.py -v
```


## 네이티브 앱 시작 — 사용하지 않는 셰이더 검증과 모듈 import 생략

고대비, 투명도 줄이기, 간소화 그래픽 정책이 GPU 효과를 금지하면
시작 시 셰이더 파일을 읽거나 해시하지 않는다. 최초 GPU 효과 허용 시 기존
크기 및 SHA-256 검증을 실행하고 결과(실패 포함)는 기존 호스트 수명 동안
재사용한다. GPU 효과가 처음부터 허용되면 이전처럼 검증 후 사용한다.
계산기 전용 intent 모듈은 계산기 호스트 생성 시, 설치용 desktop-entry
도구는 실제 등록 정보 생성 시에만 import한다. 설치 공유 잠금은 유지한다.

로컬 Python 정책 재현에서 허용/금지 전환과 검증 결과의 10개 조합이
일치했고 검증 전 파일 손상을 감지했다. GPU 금지 상태에서 정상적인
셰이더 팩의 파일 읽기는 3회에서 0회로 감소한다. 임시 48KiB 바이너리
fixture의 온 파일 캐시에서 생략되는 검증 경로는 약 0.145ms(7회 중앙값).
실제 네이티브 앱 로딩 시간 및 Qt 동작 측정은 아니다.

```sh
python3 -B -m unittest discover -s apps/native/tests -p test_native_package.py -v
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -B -m unittest apps.native.tests.test_qml.QmlTests.test_shader_check_is_deferred_until_effects_are_allowed apps.native.tests.test_qml.QmlTests.test_calculator_intents_are_not_loaded_by_gallery_startup -v
```


## 작업 관리자 스냅샷 뷰 및 선택 경로

같은 세대의 정렬/검색/트리 결과(최대 512행)를 한 번 계산하여 재사용한다.
검색, 정렬, 트리 모드, 접기, 새 스냅샷 및 종료 확인 시 무효화한다.
UI용 행은 매번 새로 만들며 현재 선택 토큰, UID, pidfd 지원 및 종료 가능
여부를 계산한다. 선택 갱신은 전체 UI 행을 만들지 않고 실제 선택 행만
변환한다. 종료 및 GPU 조회의 신원/토큰 검증은 변경하지 않는다.

로컬 Python에서 기존/새 함수 본문과 동일한 알고리즘으로 4,096개 합성
프로세스, 48개 검색·정렬·트리 조합의 결과/선택 비교 총 488개가 일치했다.
7회 교차 측정 중앙값(기존 100회, 변경 300회 반복, 온 뷰 캐시, 모의
비루트 UID): 일반 목록 2.048→0.396ms(5.17배), 트리 목록
7.229→0.436ms(16.57배), 첫 표시 행 선택은 일반 2.051→0.00154ms,
트리 7.292→0.00164ms였다. 첫 행 선택은 특히 유리한 조건이므로 전체
앱이나 일반 선택 지연으로 해석하지 않는다. 실제 Qt 변환, /proc 읽기,
렌더링 및 최초 뷰 구성 시간은 측정에 포함하지 않았다.

```sh
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -B -m unittest apps.native.tests.test_qml.QmlTests.test_process_view_reuses_raw_rows_but_not_action_metadata -v
```


## 메모 앱의 기존 SQLite 저장소 재개방

현재 스키마(version 3)의 저장소는 읽기 트랜잭션 안에서 전체 스키마와 컬럼
검증을 수행하고, 불필요한 쓰기 예약과 user_version 재기록을 생략한다.
신규/이전 스키마는 기존의 쓰기 트랜잭션으로 생성·마이그레이션하고
잠금을 획득한 뒤 버전을 다시 읽어 동시 마이그레이션에 대응한다.
파일 권한, 스키마 변조 검사, 트랜잭션 및 데이터 보존 정책은 유지한다.

실제 임시 SQLite 파일에서 기존/신규 초기화 함수와 같은 본문을 사용해
100회 재개방을 7회 교차 측정한 중앙값은 2.1079→0.1918ms(약 10.99배).
다른 연결이 BEGIN IMMEDIATE 및 미커밋 변경을 유지할 때 기존 경로는
database is locked, 새 경로는 마지막 커밋 내용을 정상 조회했다.
신규·v1·v2·v3·미지원 v42 및 변조 스키마 검증을 확인했다.
파일시스템/SQLite 설정에 따라 수치는 달라지며 Qt 첫 화면, 실제 앱
전체 로딩 및 저장 작업의 개선 수치가 아니다.

```sh
python3 -B -m unittest discover -s apps/native/tests -p test_notes.py -v
```


## 메모 본문 검색 SQLite 왕복 감소

메타데이터 검색 결과 중 제목/태그 및 정규화 캐시로 판단할 수 없는 본문만
최대 32개 단위의 파라미터화된 IN 조회로 읽는다. 메타데이터와 본문은 기존
read savepoint에 유지되며 출력 순서, 캐시 입장 순서, 16MiB 캐시 한도,
외부 변경 및 롤백 무효화 정책은 유지한다. 빈 검색은 본문을 읽지 않는다.

로컬 Python/SQLite 실제 임시 DB(2,000개 합성 메모, 활성 1,818개)에서
기존 및 변경 함수 본문을 비교했다. 108개 검색/휴지통/정렬/태그 조합이
일치했다. 미일치 검색의 콜드 본문 캐시에서는 본문 SELECT 1,818→57회
(96.9% 감소), 7회 교차 측정 중앙값 16.197→13.985ms(1.16배)였다.
온 캐시의 동일 검색 중앙값은 6.572→6.442ms였다. OS 캐시는 온 상태이며
실제 Qt 앱 시작 및 화면 렌더링은 포함하지 않는다.

```sh
python3 -B -m unittest apps.native.tests.test_notes apps.native.tests.test_notes_cache -v
```


## 파일 관리자 최초 폴더 스캔의 파일 분류

일반 파일 경로의 확장자는 pathlib 객체 생성 없이 basename에서 추출하며,
끝 구분자·점 경로·끝 점·Path 입력은 기존 pathlib 경로로 처리한다.
외부 열기 후보는 일반 파일/실행 비트/확장자 검사 후 기존 금지 문자와
동일한 컴파일 정규식으로 전체 경로를 검사한다. 실제 열기 시의 inode,
파일 헤더 및 재검증은 변경하지 않는다.

로컬 Python에서 실제 임시 디렉터리의 5,000개 파일/폴더/링크/FIFO를
대상으로 기존/변경 분류 함수를 포함한 스캔 본문을 비교했다. 행과 파일
식별 정보 3,391개가 모두 일치했다. 경로 10,013개(각 5개 파일 모드),
전체 유니코드 코드포인트 1,114,112개의 금지 문자 판정도 일치했다.
긴 한글 상위 경로, OS 캐시가 온 조건에서 7회 교차 측정(회당 5회)
중앙값 143.326→36.601ms(3.92배). 실제 Qt 렌더링 및 전체 앱 로딩은
포함하지 않으며 짧은 경로/느린 저장장치에서는 향상 폭이 달라질 수 있다.

```sh
python3 -B -m unittest apps.native.tests.test_files apps.native.tests.test_files_open apps.native.tests.test_files_preview -v
```


## 작업 관리자 최초 목록과 CPU 측정 분리

기본 작업 관리자의 첫 조회는 기존 첫 /proc 스냅샷에서 공개 행과 신원 정보를
분리하여 one-shot Future로 전달한다. GUI의 기존 50ms 폴링에서 먼저 표시하고,
CPU 값은 두 번째 관측까지 unknown으로 둔다. 기존 350ms 샘플 구간, 두 번째
관측, 신원/선택 토큰 갱신, busy 상태와 종료/GPU 요청 차단은 유지한다. 완료된
결과가 이미 있으면 중간 목록을 건너뛰며, 종료 후 중간 결과는 반영하지 않는다.
별도 주입 reader와 반복 조회는 기존 경로를 유지한다.

로컬 Python에서 기존 스캔/결합 함수와 동등한 본문, 실제 임시 proc 형태 파일
512개 및 누락 stat 항목을 사용했다. 첫 관측의 unknown CPU/신원 분리와
두 번째 관측의 PID 이름 변경 및 사라진 항목을 검증했다. 511행 조건에서
50ms 폴링을 모사한 7회 교차 중앙값: 첫 목록 준비 401.562→50.465ms
(7.96배), 변경 후 최종 관측 401.598ms. 실제 Qt/QML 렌더링, 호스트의
GPU/메모리 조회 및 전체 앱 실행은 측정하지 않았다. 이는 첫 목록 전달
시점을 앞당기는 것이며 CPU 측정 자체를 단축하지 않는다.

```sh
python3 -B -m unittest apps.native.tests.test_process_resources -v
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -B -m unittest apps.native.tests.test_qml.QmlTests.test_default_process_manager_displays_initial_rows_during_cpu_sample -v
```


## 셸 및 네이티브 공통 테마 대비 연산

ThemeCatalog.js는 256개 RGB 채널의 선형 휘도를 한 번 계산하고, 색 보정
검색 중 배경 휘도와 원본 RGB를 재사용한다. 후보 색은 기존 mix/hex와
같은 순서로 보간 및 반올림하며 성공한 색만 문자열로 변환한다. 기존 대비
임계값, 첫 유효 색, fallback 및 24개 paletteCache 정책은 유지한다.

V8에서 실제 이전/변경 JS를 실행하여 휘도/대비 8,192개, 색 보정 512개,
실제 밝은/어두운 기본 팔레트 및 옵션 192개(총 8,896개) 결과가 일치했다.
128개 사용자 지정/액센트 팔레트의 캐시 미스 일괄 해석 5회 교차 측정
중앙값 496→343ms(1.45배). Date.now 기준이며 Qt JS 엔진, 실제 초기 화면
렌더링 및 전체 셸 시작 시간은 포함하지 않는다.

```sh
node tests/test_theme_catalog.js
```


## 전체 로딩 목표 판정의 입력 검증

비교 도구는 양쪽 보고서가 단순히 같은 설정인지만 확인하지 않고, 실제
비교 계약(schema 2, software/virtual-kwin, 1280×800, plasma-compat,
pageState 공통 경로)을 검증한다. 요청한 반복 횟수·폴링 주기도 확인한다.
중복 JSON 키, 비유한 숫자, 잘못된 시리즈, 표현 범위를 벗어난 비율은
불완전한 측정으로 처리하고 목표 달성으로 판정하지 않는다. 이는 성능
측정의 정확성을 위한 변경이며 추가적인 실제 실행 속도 향상 수치가 아니다.

```sh
python3 -B tests/test_shell_latency.py
```


## 데스크톱 항목 원본 아이콘 필드 파싱

원본 아이콘 스캔에서 Name/Comment 등 아이콘과 무관한 필드는
정규식 실행 전에 제외한다. 기본 Icon 키와 이스케이프 없는 값은
문자열 경로를 사용하며 지역화 Icon 키·이스케이프·Desktop Action 제외
규칙 및 파일 읽기 한도는 유지한다.

로컬 Python에서 기존 및 변경 파서 본문, 실제 임시 desktop 파일을
사용하여 무작위 20,000줄(구역 경계 추가 포함)과 1,000개 파일의
결과가 모두 일치했다. 파일당 72개의 지역화 Name/Comment/GenericName
필드를 갖는 합성 파일 1,000개의 온 OS 캐시 읽기/파싱 7회 교차 측정
(회당 3회) 중앙값은 76.554→27.908ms(2.74배)였다. 전체 아이콘 탐색,
Qt 렌더링 및 셸 시작 시간은 포함하지 않는다.

```sh
python3 -B tests/test_app_icons.py
```


## 비정상적으로 큰 설정 배열 정규화

일반적인 64개 이하 배열은 기존 필터를 유지한다. 큰 배열의 중복 제거는
null-prototype 조회로 반복 indexOf를 제거하고, 즐겨찾기 테마는 처음 32개
유효 ID를 수집하면 중단한다. 순서, 유효성 규칙, 제한 및 프로토타입 이름
처리는 유지한다. V8에서 실제 이전/변경 모듈 및 의존 모듈로 6,147개
결과 비교가 일치했다. 7회 교차 측정의 중앙값(ms):
- oversized themes: 540.500000 → 0.013667 (39548.78배)
- late widget duplicate: 108.666667 → 1.260000 (86.24배)
- typical normalize: 0.024500 → 0.025500 (0.96배)

20,000개 배열은 비정상적으로 큰 합성 입력이다. 일반 설정의 전체
normalize 시간도 비교했으며 실제 Qt/셸 시작 시간은 측정하지 않았다.
기존 스키마 테스트와 추가 회귀를 V8 assert 어댑터에서 실행했다
(548개 검증); 실제 Node 실행과 Qt 통합 검증은 별도 필요하다.

```sh
node tests/test_settings_schema.js
```


## 앱 검색 후보 복구의 제한된 작업량

오타·한영 자판·축약 이름 복구는 기존대로 최대 5개 결과를 반환한다.
각 등급은 최초 5개 후보만 유지하고, 최상위 등급의 5개가 확정되면
탐색을 종료한다. 한영 자판 후보가 하나라도 있으면 오타 비교는
불필요하므로 중단한다. 직접 검색의 단어 검사는 단순 반복문으로
실행하고 축약 이름의 정규식 조건은 검색당 한 번만 평가한다.
기존 카테고리 필터, 등급 우선순위, 정렬 순서 및 복구 비활성 경로를 유지한다.

실제 이전/변경 JS를 V8에서 5,000개 합성 앱의 22개 질의,
4개 카테고리, 복구 활성/비활성 및 개별 복구 함수 조합으로 비교:
440개 결과 일치. 7회 교차 측정 중앙값(회당 질의별 40회):
- 일반 검색: 2.986 → 2.804ms (1.06배)
- 복구 검색: 5.017 → 4.208ms (1.19배)
- 축약/혼합 이름 복구: 4.650 → 3.167ms (1.47배)

V8의 Date.now 기준, 캐시 미스 검색 계산만 측정했다. 실제 Qt 엔진,
화면 렌더링 및 전체 앱 시작 시간은 포함하지 않는다. 기존 테스트와
추가 조기 종료/등급 회귀 테스트 53개를 V8 어댑터에서 실행했다.

```sh
node --test tests/test_launcher_logic.js
```


## 공유 목록의 중간 삽입 및 삭제 계획

삭제할 행은 기존과 동일하게 역순 인덱스로 기록하고, 살아남은 행은
한 번의 순회로 압축한다. 살아남은 키가 목표 순서의 부분 수열이면
LIS 및 반복 indexOf/splice 없이 역순 삽입 계획을 생성한다.
기존 삭제/삽입/이동 순서와 키 중복 제거를 유지한다. 재정렬은 기존
LIS 경로를 계속 사용한다.

V8에서 실제 이전/변경 JS의 패치 배열 자체를 비교했다. 네 키의
4,225개 순서 조합, 2,000개 무작위 조합과 7개 대형 시나리오
(6232개)에서 완전히 일치했다. 5,000개 합성 키의 7회 교차
측정 중앙값(ms, 회당 80회, Date.now):

- cold: 0.7000 → 0.5125 (1.37배)
- append: 0.7375 → 0.6125 (1.20배)
- interleaved: 8.9875 → 0.9375 (9.59배)
- remove half: 0.7625 → 0.5250 (1.45배)
- replace alternating: 8.9625 → 1.1625 (7.71배)
- move one: 7.5500 → 7.5750 (1.00배)
- unchanged: 0.8250 → 0.7125 (1.16배)

이는 패치 계획 계산만의 수치이며 실제 ListModel 변경, Qt 렌더링
및 전체 셸 로딩을 포함하지 않는다. 재정렬 경로의 비용도 함께 기록한다.

```sh
node --test tests/test_list_sync.js
```


## 가벼운 브리지 명령의 모듈 import 지연

상태/볼륨 등 일반 명령에 필요하지 않은 gettext, configparser, hashlib,
tempfile, unicodedata, urllib.parse는 실제 사용 함수 내부에서만 import한다.
창 번역, 저장소 신원 해시, 경로 안전 검증, 바로가기 파싱, 잠금 준비,
기본 앱 및 시작 앱 처리의 함수 본문과 기존 오류 처리 정책은 유지한다.

로컬 Python에서 실제 기존 import 헤더와 변경 헤더를 각각 새 인터프리터
(-I -S -B)로 실행했다. 선택 모듈 여섯 개의 초기 로드는 6→0회,
7회 교차 측정(회당 20 프로세스) 중앙값 53.055→43.432ms(1.22배,
18.14% 감소). 프로세스 생성 및 import 시간의 합이며 전체 bridge.py
실행, 실제 D-Bus 응답 및 Qt 셸 시작 시간은 포함하지 않는다. 선택 기능을
최초 사용할 때는 해당 import 비용을 지불한다. 실제 브리지 모듈을
새 프로세스에서 로드하여 모의 glance와 저장소 해시를 검사하는
회귀 테스트를 추가했다.

```sh
python3 -B tests/test_bridge_protocol.py
python3 -B tests/test_bridge_helpers.py
python3 -B tests/test_swaylock_suspend.py
```


## 사용자 지정 모션 곡선 중복 해석 제거

공통 resolve에서 custom, keyframes, timeline의 기하학 곡선을
레시피당 한 번 계산한다. 역할마다 독립 배열을 복사해 기존 객체
변경의 격리와 기존 점 좌표를 유지한다. 기본/물리 곡선, press/exit,
접근성 정책 및 채널별 타임라인 트랙은 변경하지 않는다.

실제 이전/변경 JS의 V8 비교: 기본 레시피, 디저트, 6개 채널,
8개 곡선 모드, 두 설정 조합 및 4개 접근성/활성 상태의 15,360개
해석 결과가 모두 일치했다. 별도 배열 및 새 해석의 독립성 회귀 추가.
7회 교차 측정 중앙값(회당 1,800회, Date.now, ms/resolve):

- auto: 0.03556 → 0.03500 (1.02배)
- custom: 0.03778 → 0.03222 (1.17배)
- keyframes: 0.05944 → 0.04278 (1.39배)
- timeline: 0.14167 → 0.08444 (1.68배)

JS 레시피 계산만 측정했다. 실제 Qt 화면 구성, 애니메이션 FPS,
전체 셸 로딩 시간은 포함하지 않는다.

```sh
node --test tests/test_hig_motion.js
```


## Plasma 상태 칩의 독립 조회 병렬화

초기 및 반복 glance에서 Wi-Fi와 DND의 읽기 전용 CLI 조회를
동시에 실행한다. 각 기존 타임아웃, 반환 필드 및 unknown 값은 유지한다.
독립 세션 및 네이티브 이벤트가 Wi-Fi를 소유하는 경로는 기존 직렬
처리를 유지해 불필요한 작업자 스레드를 만들지 않는다.

로컬 Python에서 동일한 분기와 함수 본문의 36개 반환값 비교와
barrier 동시 실행 검증을 통과했다. 각 조회에 40ms 지연을 모사한
7회 교차 측정 중앙값은 80.271→40.861ms(1.96배), 60ms/15ms 지연은
75.241→60.743ms(1.24배)였다. 즉시 반환하는 모의 조회에서는
스레드 생성 비용 약 0.228ms가 추가되었다. 실제 NetworkManager/KConfig,
Qt 렌더링 및 전체 셸 시작 시간은 측정하지 않았다.

```sh
python3 -B tests/test_bridge_protocol.py
```


## 네이티브 테마의 동일 배경 대비 한도 재사용

패널, 카드, 컨트롤의 최종 배경색 및 ink/muted 조합으로만 결정되는
material_opacity를 동일 배경에서 중복 계산하지 않는다. 호스트는
마지막 색상 튜플 하나와 세 불변 계산 결과만 유지한다. 배경이나
전경색 변경 시 새 한도를 계산하며, GPU/접근성/배터리 정책의 조회와
판정은 이전과 동일하다.

로컬 Python에서 기존/변경 계산 구간과 현재 material_opacity 본문을
재현해 1,024개 합성 팔레트의 색상 변경 및 반복 적용 14,336개 결과를
비교했다. 모두 일치했다. 카드/컨트롤 배경이 같은 합성 테마
(window #F9EEF1, card/control #FFFFFF, ink #33252B, muted #765963)의
7회 교차 중앙값:
- 캐시 없는 대비 한도 계산: 0.20205 → 0.13819ms (1.46배)
- 동일 색상 재적용: 0.20486 → 0.000424ms (약 483배)

후자는 호스트 캐시에 적중한 작은 계산 구간이며 전체 테마 로딩,
설정 파일 읽기, Qt 렌더링이나 앱 실행 시간은 포함하지 않는다.
순수 계산과 실제 Qt 호스트에 대한 회귀 테스트를 추가했다.

```sh
python3 -B -m unittest apps.native.tests.test_core -v
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -B -m unittest apps.native.tests.test_qml.QmlTests.test_material_bounds_reuse_only_identical_color_snapshot -v
```


## 메모 앱의 선택 기능 모듈 지연 로딩

일반 편집/검색 시작 경로에서 백업, 문서 입출력 및 Markdown
미리보기 모듈을 가져오지 않는다. 각각 기존 Slot에서 최초 호출 시
가져오며 Python의 모듈 캐시를 그대로 이용한다. 저장소와 초안 복구는
기존처럼 즉시 초기화한다. 실제 작업의 로컬 경로 검사, 원자적 파일
게시, 본문 검증 및 HTML 안전 경계는 변경하지 않는다.

로컬 Python에서 메모 저장소/호스트 공통 표준 라이브러리 임포트 이후,
지연되는 string 및 html.parser 계열 의존성만 별도로 측정했다.
42개 격리 인터프리터(-I -S -B, 21회 교차)의 중앙값은 eager
3.674101ms, 생략 경로 0.000762ms였다. 이는 표준 라이브러리
임포트 구간만의 측정이며 실제 NotesHost, SQLite 초기화 및 Qt
렌더링은 포함하지 않는다. PySide6가 없는 환경에서는 실제 앱
시작 검증을 할 수 없으므로 첫 사용과 복구를 함께 확인하는 새
subprocess 회귀 테스트를 추가했다.

```sh
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -B -m unittest apps.native.tests.test_qml.QmlTests.test_notes_optional_helpers_load_only_on_first_use -v
```


## 파일 스캔의 확장자와 공통 상위 경로 검사 재사용

실제 scandir 일반 파일에 대해 미리보기 및 외부 열기 분류에서
확장자를 한 번만 계산한다. 이미 절대 경로로 해석한 공통 디렉터리의
금지 문자 검사는 한 번만 수행하고 실제 파일명은 각각 검사한다.
일반 파일 이외에는 기존처럼 두 기능을 제공하지 않는다. 실제 열기 시
validate_open의 전체 경로, inode 및 파일 접두어 검증은 변경하지 않는다.

로컬 Python에서 현재 및 변경 스캔/분류 함수 본문을 재현했다.
실제 5,000개 파일시스템 항목의 스냅샷 및 3,391개 식별 정보가 일치했다.
실제 정상/금지 문자 부모 디렉터리 및 두 심볼릭 링크 별칭의 48개
행과 식별 정보도 일치했다. 7회 교차 측정(회당 5회, 긴 한글 경로,
온 OS 캐시) 중앙값 34.6311 → 30.7788ms (1.13배, 11.1% 감소).
Qt 렌더링과 전체 앱 시작 시간은 포함하지 않는다.

```sh
python3 -B -m unittest apps.native.tests.test_files -v
```


## 한글 혼합 이름 검색의 코드 단위 비교

완성형과 초성이 섞인 복구 검색에서 글자별 initials 호출, 정규식,
임시 문자열 대신 UTF-16 코드 단위와 한글 음절의 초성 산술 비교를
사용한다. 기존 시작/중간/정확 일치 등급과 유니코드 비교 규칙을 유지한다.

실제 이전/변경 JS를 V8에서 비교했다. 모든 65,536 UTF-16 코드
단위와 19개 초성(1,245,184개), 10,000개 무작위 문자열,
5,000개 합성 앱의 13개 검색어 및 4개 카테고리에서 ranked와
recoverNameForms 104개 결과를 비교해 총 1,255,288개 모두 일치했다.
7회 교차 중앙값(질의당 25회, Date.now, ms):
- 혼합 이름 복구: 5.512 → 4.116 (1.34배)
- 전체 혼합 검색: 7.860 → 6.636 (1.18배)
- 일반 검색 비교: 2.613 → 2.667 (약 2% 증가)

기존/추가 JS 회귀 54개를 V8 Node API 어댑터에서 실행했다.
캐시 미스의 순수 JS 계산 시간이며 Qt 렌더링/전체 시작 시간은 아니다.

```sh
node --test tests/test_launcher_logic.js
```


## 독립 세션 초기 기능 확인의 독립 조회 병렬화

KWin 페어링 가능 여부, 세션 관리자 probe, logind 로컬 세션 조회를
동시에 진행한다. KWin 이외에는 페어링을 호출하지 않는다. 기존
세션 관측 결과를 전달받은 뒤 잠금 도구와 전원 권한을 확인하며,
실제 동작 실행 경로 및 재검증은 변경하지 않는다.

로컬 Python에서 변경 함수와 기존 순차 조회 및 capabilities의
독립 세션 결과 조립을 재현했다. 768개 반환 조합 일치 및 KWin/기타
분기의 barrier 동시 실행 검증을 통과했다. 7회 교차 중앙값(ms):
- KWin, 모의 조회 40/40/40ms: 120.404 → 41.082 (2.93배)
- KWin, 모의 조회 60/15/40ms: 115.426 → 60.946 (1.89배)
- 기타, 모의 조회 40/40ms: 80.230 → 40.878 (1.96배)
- KWin, 즉시 반환: 0.000238 → 0.371165 (약 0.371ms 추가)

이는 독립 조회 구간만의 모의 지연 측정이다. 실제 D-Bus, 세션
관리자, Qt 초기화 또는 전체 로딩 시간의 실측은 아니다.
저장소에는 실제 capabilities 분기와 조회 실패의 회귀를 추가했다.

```sh
python3 -B tests/test_bridge_protocol.py
```


## 공통 네이티브 모듈의 선택 의존성 지연 임포트

계산기 전용 Unicode 정규화와 Decimal 연산 모듈은 calculate의
해당 처리 단계에서 임포트하고, hashlib은 실제 shader_pack_ready
호출에서 임포트한다. 계산기의 문법, 정확도와 범위 제한, 셰이더
크기 및 SHA-256 검증은 변경하지 않는다. GPU가 비활성화된 앱은
기존 셰이더 검사 지연 경로와 함께 해시 모듈 임포트도 생략할 수 있다.

로컬 Python의 격리 인터프리터 62개(-I -S -B, 각 경로 31회,
교차 실행)에서 기존/변경 임포트 헤더와 상수 정의의 중앙값은
9.053164 → 4.981731ms(1.82배, 약 4.07ms 감소)였다. ROOT 경로
해석은 고정 경로로 대체하고 나머지 공통 헤더는 동일하게 실행했다.
전체 core 또는 Qt 초기화 시간은 아니며, 다른 모듈이 이미 의존성을
로드했다면 절감 효과는 작아진다. 처음 기능을 사용하면 임포트 비용이
발생한다. 로컬에서 복사한 기존/변경 함수 본문으로 계산식 10,013개
결과와 실제 임시 셰이더 파일 5개 상태를 비교해 일치를 확인했다.
저장소에는 격리 프로세스 임포트 회귀 테스트를 추가했다.

```sh
python3 -B -m unittest apps.native.tests.test_core -v
```


## 앱 색인 생성 시 불가능한 오타 후보 추출 생략

정규화된 이름에 한글 완성형이 없으면 한글 오타 후보를 추출하지
않고, 연속된 영문 소문자 네 글자가 없으면 영문 후보 분리를
생략한다. 혼합 이름과 NFKC 정규화, 음절/단어 길이 제한, 정렬
및 기존 후보 배열 구조는 유지한다.

실제 이전/변경 JS V8 비교에서 무작위 이름 10,000개 전체 색인과
5,000개 합성 앱의 영문/혼합/한글 색인 및 108개 검색 결과가 일치했다.
7회 교차 중앙값(회당 12회 색인 생성, Date.now, ms):
- 영문: 32.750 → 29.917 (1.09배)
- 영문/한글 혼합: 72.917 → 73.500 (약 0.8% 증가)
- 한글: 87.917 → 77.417 (1.14배)

세 구현을 비교해 영문과 한글 중심의 개선을 우선하는 경로를
선택했다. 혼합 측정에서는 작은 증가가 있었다. 기존 및 추가
회귀 55개를 V8 Node API 어댑터에서 실행했다. 실제 Qt
DesktopEntries 읽기, 렌더링과 전체 셸 로딩 시간은 미측정이다.

```sh
node --test tests/test_launcher_logic.js
node tests/benchmark_launcher_catalog.js
```


## 설정 스냅샷 복제의 일반 속성 빠른 경로

일반 JSON 속성은 직접 대입하고 상속된 속성 이름과 충돌하는
경우에만 기존 defineProperty 경로를 사용한다. __proto__,
constructor, 상속 setter 및 열거/쓰기/설정 가능 속성 정의를
기존과 동일하게 유지한다. 배열과 중첩 객체 복제 및 스냅샷
독립성은 변경하지 않는다.

실제 이전/변경 JS V8 비교에서 3,000개 무작위 중첩 객체의
301,689개 재귀 값/속성 비교가 일치했다. 상속 setter 호출은 0회.
기본 설정 및 할 일 100개와 사용자 테마 8개가 있는 합성 설정
결과도 일치했다. 7회 교차 중앙값(ms, 복제 2,000회/정규화 500회):
- 기본 설정 복제: 0.074 → 0.028 (2.64배)
- 복합 설정 복제: 0.6835 → 0.2695 (2.54배)
- 기본 설정 정규화: 0.052 → 0.048 (1.08배)
- 복합 설정 정규화: 0.962 → 0.920 (1.05배)

기존 및 신규 설정 테스트를 V8 Node API 어댑터에서 실행했다:
PASS settings schema: 557 migration, validation, privacy, schedule, and preset assertions. 실제 Qt JS 엔진, 저장 I/O 및 셸 로딩 시간은 포함하지 않는다.

```sh
node tests/test_settings_schema.js
```


## 독립 네이티브 앱 시작 시간 비교

`tests/benchmark_native_startup.py`는 동일한 실제 CLI 및 QML을
기준/후보 Git 체크아웃에서 교대로 실행한다. 계산기, 갤러리, 메모,
파일 관리자(500개 일반 파일), 작업 관리자(실제 /proc)의 5개 앱을
새 HOME/XDG 경로 및 offscreen 소프트웨어 Qt 환경에서 측정한다.
기존 사용자 설정, 메모, 즐겨찾기는 사용하지 않는다.

- rootMs: 부모의 작업자 프로세스 시작 직전부터 QML root 생성까지.
- readyMs: QML root 이후 이벤트 루프의 준비 확인까지. 파일은 초기
  디렉터리 전체, 작업 관리자는 최종 샘플, 메모는 저장소/초안 준비를
  확인한다. 두 값 모두 시작 시점부터의 경과 시간이다.
- firstRowsMs(작업 관리자): QML root 생성 이후 첫 비어 있지 않은
  공개 행 스냅샷 관측까지. 초기 미리보기와 최종 CPU 샘플을 구별한다.
  이 값도 p50/p95 목표 검증에 포함한다.
- 각 지표의 원시 샘플, p50/p95 및 속도비를 보존한다. 불완전한 실행,
  QML 경고, 다른 Python/Qt 버전, 체크아웃 변경은 실패 처리한다.

두 깨끗한 체크아웃을 준비한 뒤 동일한 PySide6 환경에서 실행:

```sh
python3 -B tests/benchmark_native_startup.py --baseline /path/to/base \
  --candidate /path/to/candidate --runs 5 --target-speedup 100
```

종료 0은 선택한 모든 지표의 목표 달성, 2는 완료했으나 목표 미달,
1은 측정 불완전이다. Native apps CI의 별도 비교 작업은 PR base/head를
동일 실행기에서 비교하고 목표 미달은 notice로 기록한다.
실제 사용자 Wayland/GPU 프레임 표시와 OS 부팅은 포함하지 않는다.
측정 프로필 v2는 Linux의 공통 monotonic 시계를 사용해 Python
프로세스 생성 및 작업자 스크립트 초기 임포트까지 포함한다.
부모의 임시 프로필/파일 생성 시간은 제외한다. v1과 직접 비교하지 않는다.
파일시스템 캐시는 강제로 비우지 않으며, 실제 /proc 상태는 변할 수
있다. 두 체크아웃의 생성 자산 상태도 동일하게 준비해야 한다.
로컬 Python 3.13.5에서 비교 계약 테스트 8개 통과; 실제 Qt 실행은
PySide6 미설치로 검증하지 못했다. 따라서 이 변경은 실측 인프라이며
현재 네이티브 앱 100배 성능 달성의 증거는 아니다.


## 접근성 팔레트 보정 단계 탐색 최적화

4.5:1 및 7:1 명암비의 보정에서는 원본이 실패한 뒤 선택한 밝기
극점 방향으로 실패→성공 전환을 탐색한다. 보정된 배경들은 공통
명암 극성을 가지며 두 배경의 대비는 최대 21/minimum으로,
minimum²보다 작다. 따라서 전경이 배경 사이에서 양쪽 대비를
충족할 수 없다. 가까운 단계부터 두 배씩 범위를 확장한 뒤 이진
탐색으로 기존 1% 단위 최초 충족 색상을 찾는다. 다른 임계값에는
기존 순차 검색을 유지한다. 반올림, 색상 비교, 접근성 계약은 동일하다.

로컬 Python 3.13.5에서 이전/변경 함수 본문을 재현해 무작위 및
회색조 3,072개와 일반 임계값 외 288개(실패 포함)의 결과가 일치했다.
7회 교차 측정 중앙값(ms/팔레트):
- 무작위 색상 혼합 96개: 1.353094 → 0.311315 (4.35배)
- 밝은 예시 테마 4.5:1: 0.107077 → 0.105124 (1.02배)
- 같은 예시 테마 7:1: 0.397699 → 0.192359 (2.07배)

전체 네이티브 앱 시작이나 Qt 렌더링이 아닌 순수 Python 보정 구간이다.
저장소에 원래 순차 탐색과 색상 전체를 직접 비교하는 회귀를 추가했다.

```sh
python3 -B -m unittest apps.native.tests.test_core -v
```


## 데스크톱 위젯 배치의 반복 재배치 제거

표시 영역에 들어가지 않는 위젯이 있으면 마지막 위젯을 하나씩
제외하며 배치를 처음부터 재계산하던 대신, 처음 실패하는 위치에서
정상 배치된 접두부를 반환한다. 지나치게 높은 위젯은 기존처럼
먼저 제외하고, 위젯 순서, 좌표, 열 개수와 높이 및 엄격한 pack의
실패 반환은 유지한다. 초기 배치와 화면 크기 변경에 적용된다.

실제 이전/변경 JS를 V8에서 비교해 12,000개 무작위 fit 및 pack
쌍과 4개 벤치마크 배치(24,004개 결과)가 모두 일치했다.
기존 및 추가 위젯 테스트 6개를 V8 Node API 어댑터에서 통과했다.
7회 교차 중앙값(회당 10,000회, Date.now, ms/fit):

- 8개 모두 배치: 0.0034 → 0.0027 (1.26배)
- 8개 초과: 0.0060 → 0.0018 (3.33배)
- 16개 초과: 0.0222 → 0.0030 (7.4배)
- 합성 100개 초과: 0.3302 → 0.0145 (22.77배)

실제 지원 위젯 수보다 많은 경우는 합성 확장성 검증이며,
Qt 카드 생성, 렌더링 및 전체 시작 시간은 포함하지 않는다.

```sh
node tests/test_widget_layout.js
```


## 최근 파일 XBEL 경로 검사 비용 절감

원본 URI의 C0 제어문자와 디코딩된 경로의 C0/C1 및 방향 제어
문자를 각각 기존과 동일한 범위의 컴파일된 정규식으로 검사한다.
urlsplit 전에 원본 URI를 검사하며, percent 인코딩, UTF-8,
로컬 호스트, 절대 경로, 상위 경로 및 기존 비공개/실행 파일
검증은 변경하지 않는다.

로컬 Python에서 이전/변경 local_path 함수 본문을 재현해 모든
Unicode 코드값에서 두 금지 문자 판정(2,228,224개), 10,013개
URI 결과를 비교했다. 모두 일치했다. 실제 임시 일반 파일 3,000개와
1,953,013바이트 XBEL 기록을 생성해 XML 파싱 및 경로/방문시각
매핑 구간을 측정했다. 매핑 전체 일치, 7회 교차 중앙값(회당 5회)
331.447 → 212.000ms (1.56배). 이 재현 구간은 최종 목록 정렬,
파일 권한 확인, 프로세스 시작 및 QML 렌더링을 포함하지 않는다.
장문의 한글 상위 경로를 사용하는 대형 합성 기록 기준이다.
실제 저장소에 원본 판정과 직접 비교하는 회귀를 추가했다.

```sh
python3 -B tests/test_recent_files.py
```
