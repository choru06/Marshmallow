# CI runtime inventory and evidence repair

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 이전 #1635 CI의 services job 148145344408는 fdopen(closefd=False) mock TypeError로 실패했고 everyday-tools job 148145335664는 runtime inventory 누락, check job 148145335851은 render_sugar_type_fit의 명시적 URI marker 누락으로 실패했다. 최신 main에서 세 원인이 여전히 남아 있음을 확인. 별도의 notification QML fixture 문제는 본 PR 범위 밖.

- start.sh 목록에 현재 존재하는 6개 필수 런타임 파일을 명시한다. optional update recovery 3개는 그대로 선택적이다.
- snapshot allocation test의 두 contextmanager 대역은 closefd를 실제 fdopen에 전달한다. production의 pinned inode 및 descriptor close 정책은 바꾸지 않는다.
- Sugar Type Fit renderer는 공통 render_scene validator를 호출한다. alias와 theme 참조를 명시적 fixture ID로 변경해 self-binding 판정도 통과. 기존 QML 경고 거부·실제 폰트·캡처 조건 유지.

검증: Git tree 전체 389개 runtime 파일과 doctor와 같은 정규식으로 검증; 기존 누락 6개 -> 0, 최종 418 required paths 모두 존재, optional 3개 제외 유지. Type Fit scene marker/legacy import/self-binding 검사 확인. Linux/Python 3.13에서 production _stamp/_read 및 기존 allocation test 본문을 추출해 실행, 기존 closefd TypeError 재현 -> kwargs 전달 후 1/1 PASS (underreported, limit, mutate 사례 포함). 전체 checkout/Qt runner는 미실행. CI 재검증 필요.

```sh
python3 -B tests/test_doctor.py
python3 -B tests/test_settings_snapshots.py
python3 -B tests/test_sugar_evidence.py
```
