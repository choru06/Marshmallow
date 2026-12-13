# OS-08 5단계: 독립 셸 업데이트 복구 및 체크포인트 롤백 기획

## 목표 및 범위

OS-08 복구 센터의 업데이트 진단 기반. 기존 `touch_session.py recover`는 미완료 트랜잭션의 이전 상태 복구 또는 커밋 완료 후 정리만 수행한다. 성공한 업데이트 이전 번들을 복구하려면 별도 체크포인트가 필요하다. 이 단계는 독립 설치 번들의 같은 VERSION 경로 안에서 검증 가능한 이전 payload로 되돌리는 CLI를 제공한다. OS 배포판/커널/패키지, 사용자 설정, 다른 버전의 설치 경로, 자동 롤백 및 그래픽 적용은 범위 밖이다. #300의 설정 복원과 별도이며 동일한 파일을 수정하지 않는다.

## 사용자 흐름

모든 셸 및 네이티브 앱을 닫고, 설치와 동일한 XDG 데이터/설정 경로의 일반 사용자로 실행한다. 기존 설치가 있는 경우 새로 받은 배포 폴더에서:

```sh
python3 -B touch_session.py recovery-status --standalone
python3 -B touch_session.py checkpoint --standalone
python3 -B touch_session.py checkpoint --standalone --apply
python3 -B touch_session.py update --standalone --apply
```

업데이트에 실패하면 먼저 `recovery-status --standalone`으로 진단한다.

| journal | 의미 및 조치 |
| --- | --- |
| interrupted | 중단된 작업: recover --standalone 미리보기 후 recover --standalone --apply |
| cleanup | 완료된 작업의 정리: 동일 recover 경로 |
| invalid | 기록 검증 실패: 변경하지 않고 기존 손상 기록 안내에 따라 수동 확인 |
| none | 중단 기록 없음: 설치 및 체크포인트 상태 확인 |

설치본과 체크포인트가 모두 검증되고 서로 다를 때, 외부 배포 폴더에서 다음을 실행한다.

```sh
python3 -B touch_session.py rollback --standalone
python3 -B touch_session.py rollback --standalone --rollback-token PREVIEW_TOKEN --apply
```

PREVIEW_TOKEN은 첫 명령의 JSON token으로 바꾼다. 설치된 번들 자체에서 rollback을 실행할 수 없다(노트북 설치는 7단계의 `laptop.py rollback` 참고). 체크포인트는 설치된 도구 또는 외부 배포본에서 생성할 수 있다. 미리보기는 쓰지 않는다. 성공한 롤백의 새 번들은 기존 트랜잭션에서 제거되므로 새 배포본은 별도로 보관해야 재설치할 수 있다.

## 구현 및 수용 기준

- recovery-status: JSON schemaVersion 1, journal none/interrupted/cleanup/invalid, installation verified/absent/invalid/unverified, checkpoint verified/identical/absent/invalid/unverified, optionalDriftCount, next. 기록이 있으면 나머지는 미확인으로 유지. 기록 구조 검증은 실제 복구 성공 보장이 아니다. 파일 내용이나 개인 경로를 JSON 결과에 넣지 않음. 상태 조회는 기존 공유 XDG 잠금 사용.
- checkpoint: 설치 기록과 실제 번들 내용/권한이 일치하는 경우에만 하나의 `.0.1.0.rollback-checkpoint/` 생성. 0700 상위 폴더, 0600 manifest(최대 16MiB), 파일 내용/권한 fingerprint, 설정 경로 및 VERSION 결합. 동일 경로의 기존 체크포인트 덮어쓰기/자동 삭제 금지. 예외는 명시적 `--replace-checkpoint`뿐이며 아래 7단계의 교체 규칙을 따른다. 스테이징 복제 검증, fsync/기존 flush_to_disk, 원자 no-replace publish. 복사 실패 시 원본 변경 없음. 전원 차단 시 남은 .rollback-stage-*는 자동 삭제하지 않음.
- rollback: 중단 기록부터 해결, 현재 설치 기록/번들 및 checkpoint 검증; 현재 receipt 바이트와 manifest 바이트 해시에 결합한 미리보기 token 및 --apply 요구. 현재 번들만 기존 transact/recover로 교체, 선택 런처 및 사용자 설정에 쓰지 않음. 체크포인트 유지. 새 번들 손상/미기록 설치는 덮어쓰지 않음. 체크포인트는 서명된 배포본이 아니며 동일 UID의 악의적 조작까지 검증할 수 없음.
- 기존 설치 XDG 잠금 및 native bundle exclusive lock, check_shell_stopped 재사용. 독립 recover --apply에도 bundle이 포함된 경우 기존 실행 검사 추가. 기존 직접 실행과 외부 쓰기를 원자적으로 막지는 못하므로 모든 셸/앱을 종료한 오프라인 절차로 한정. root 금지. Plasma 흐름 불변.
- 체크포인트는 한 슬롯으로 제거/롤백 이후에도 유지; 새 보관 전 기존 폴더를 다른 안전한 위치에 수동 보관한다. 충분한 디스크 공간이 필요하다. 설치 버전 경로가 다르거나 현재 번들이 drift 상태면 수동 복구 안내.
- 검증: 로컬 일반 사용자 테스트 RED(모듈 없음) 후 신규 8/8 PASS. 실제 임시 파일 및 installer API 대역(실제 transact는 실행하지 않음). 기존 standalone lifecycle suite에 실제 CLI 및 rollback transaction 실패 주입 3건 추가, CI 등록. 로컬 checkout DNS 및 Qt 부재로 전체 installer suite/실기 미실행. 실제 install→checkpoint→update→rollback, 원본/선택 항목 보존, 실패 중 현재 설치 복원 및 journal 정리 검증이 병합 전 release gate.
- 다음: #300 그래픽 스냅샷 병합 이후 복구 창의 읽기 전용 진단/확인 안내 연결, 외부 배포본으로의 안전한 복구 전환, 자동 체크포인트 정책 및 OS-03 시스템 업데이트는 별도 기획.

## 6단계 후속: 그래픽 복구 센터의 읽기 전용 업데이트 진단

#300의 복구 창에서 선택적으로 로드하는 RecoveryUpdateStatus.qml / UpdateRecoveryController를 제공한다. 두 PR이 모두 설치되어야 통합 패널이 나타난다. CLI는 단독 사용 가능하다. 정상 셸 및 사용자 테마에 의존하지 않고 기존 고정 복구 팔레트와 48px 조작 영역을 사용한다.

- 명시적 조회만 실행. 고정 argv의 현재 배포본 touch_session.py recovery-status --standalone을 QProcess로 호출하며 shell/임의 경로/--apply/토큰 실행 슬롯을 제공하지 않는다. 기존 XDG 환경 사용, 30초 watchdog, 16KiB 표시 데이터 한도, 직접 읽기 전용 자식만 종료. 커널 I/O hard deadline은 보장하지 않는다.
- JSON schemaVersion/enum/optional count/상태 간 일관성을 검사한 뒤 한국어 상태와 미리보기 명령을 표시한다. 중단 journal 최우선, 손상/불일치에는 명령 표시 금지, 예전 결과는 새 조회 시작 시 폐기. 조회 시점 정보이며 실제 복구 가능성을 보장하지 않는다.
- 외부 배포 폴더에서 읽기 전용 recover/checkpoint/rollback 미리보기 명령만 안내한다. 실행 중인 설치된 복구 창은 공유 잠금을 보유할 수 있으므로 실제 복구는 모든 셸·복구 창·네이티브 앱을 닫고 동일 XDG 경로에서 CLI로 명시 수행한다. 자동 롤백, 권한 상승, GUI 직접 적용 없음.
- 모델 RED import 실패 후 일반 사용자 신규 6/6 PASS. 기존 rollback 8/8, snapshot/UI/guard/launcher 29/29 재실행 통과. Qt offscreen 정상/실패/timeout 2건 추가, 로컬 Qt 부재로 미실행. #300의 통합 hook과 실제 Wayland/설치 라이프사이클 CI는 별도 검증.

## 7단계 후속: 노트북 업데이트 직전 자동 체크포인트와 콘솔 롤백

로드맵 71. `laptop.py update`가 점검(실행 파일·설정 검사)을 마친 뒤 설치본 교체 직전에 체크포인트를 자동으로 남긴다. 데이터 경로는 기존 노트북 흐름과 같은 `--data-home ~/.local/share/marshmallow-laptop`이다.

- 순서: `recovery-status`로 진단. interrupted/cleanup 기록은 update --apply가 어차피 먼저 하던 recover --apply를 앞당겨 실행한 뒤 다시 진단한다. invalid 기록은 멈춘다. installation absent면 건너뛴다. installation이 verified가 아니거나 checkpoint가 invalid면 아무것도 쓰지 않고 업데이트를 중단한다. identical이면 그대로 둔다. 그 밖에는 `checkpoint --standalone --apply --replace-checkpoint`를 실행하고 실패하면 업데이트하지 않는다. 사용자가 `update --no-checkpoint`를 명시한 경우에만 이 단계를 건너뛴다.
- 교체 규칙(`--replace-checkpoint`): 현재 설치본이 설치 기록과 일치하고 기존 체크포인트가 검증될 때만 교체한다. 같은 내용이면 `unchanged`로 기존 폴더(inode)를 유지한다. 새 복사본을 `.rollback-stage-*`에 만들고 기존 단계와 같이 내용·manifest·fsync 검증을 마친 뒤, 기존 체크포인트가 처음 검증한 바로 그 폴더이고 여전히 검증되는지 다시 확인한다. 이어서 renameat2(RENAME_EXCHANGE)로 두 폴더를 한 번에 맞바꾼다. 따라서 어느 시점에 멈춰도 체크포인트 이름에는 완전한 체크포인트 하나가 있다. 맞바꾼 뒤 새 체크포인트 검증에 실패하면 다시 맞바꿔 이전 체크포인트를 복원한다. 성공하면 스테이징 이름으로 옮겨진 이전 체크포인트를 같은 폴더인지 확인한 뒤 지운다. 삭제 중 전원이 끊기면 `.rollback-stage-*`가 남을 수 있으며 자동 삭제하지 않는다. RENAME_EXCHANGE를 지원하지 않는 파일 시스템에서는 교체하지 않고 수동 보관을 안내한다.
- 셸 설정: `~/.config/marshmallow-touch.json`이 있으면 기존 `settings_snapshots.py create`(OS-08 3단계 형식 그대로)를 실행한다. 최선 노력 단계라 실패(실행 중인 Quickshell, 32개 상한, XDG_RUNTIME_DIR 없음 등)는 안내만 하고 업데이트를 막지 않는다. 복원은 기존 preview/restore로 appearance·accessibility·graphics 묶음만 가능하며, 미래 schema나 손상 파일 전체 복원은 기존 .last-good 절차를 따른다.
- `laptop.py rollback [--details]`: 진단 후 미리보기만 한다. 복원 지점 보관 시각, 현재 receipt와 manifest 사이 변경 수(`--details`면 경로), 토큰과 적용 명령을 출력한다. `laptop.py rollback --rollback-token TOKEN --apply`가 기존 touch_session rollback 2단계 확인을 그대로 실행한다. 그래픽 세션 없이 TTY·콘솔에서 동작한다.
- 설치된 번들에서 실행할 때: 기존 규칙대로 설치본의 touch_session은 자기 번들을 교체하지 않는다. 대신 설치본 도구의 읽기 전용 진단에서 설치본과 체크포인트가 모두 verified일 때만 체크포인트 안의 이전 버전 `touch_session.py`로 rollback을 실행한다. 이 도구는 체크포인트 폴더에서 `-B`로 실행되어 아무것도 쓰지 않고, 같은 receipt·manifest 토큰과 transact 경로를 쓴다. 이전 도구가 새 receipt(새 앱 메뉴 항목 등)를 읽지 못하면 쓰기 전에 거부하므로 배포 폴더에서 다시 실행한다. 동일 UID의 악의적 조작은 기존과 같이 범위 밖이다.
- 시작 실패 안내: `compositor_start_guard.py`는 노트북 설치 경로(`marshmallow-laptop/marshmallow-standalone/VERSION`)에 체크포인트가 있을 때만 시작 실패·반복 실패 알림에 `laptop.py rollback` 명령 한 줄을 덧붙인다.
- 검증: 일반 사용자 임시 홈에서 실제 touch_session CLI로 설치→체크포인트→업데이트→교체→미리보기→설치 폴더에서 적용, 설치본 변조·체크포인트 변조 시 중단, 설정 스냅샷 생성과 실패 시 계속을 확인했다. 교체 실패 주입(복사·flush 실패, RENAME_EXCHANGE 미지원, 교체 직전 기존 체크포인트 변조, 게시 후 검증 실패 시 되돌림)은 touch_rollback 단위 검사로 확인했다. 실제 노트북 TTY에서의 시작 실패→롤백→재로그인은 미확인이다.
