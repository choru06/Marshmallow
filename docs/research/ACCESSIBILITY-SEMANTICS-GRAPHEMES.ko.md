# 공개 기술 연구 19 — 접근성·의미 기반 UI·한글/이모지 편집

2026-12-04 · KIT-C04 / IME-C01 / AI-B06 · [앱/입력 연구](APP-COMPATIBILITY-AND-INPUT.ko.md)
범위: #16 MallowKit QML 정적 대조, Qt/AT-SPI/Orca 공개 명세, 실제 Unicode grapheme segmentation fixture. Linux 6.18.64, Python 3.13.5, regex 2026.5.9. 현재 연구 환경에 PySide6/PyQt6 및 qmltestrunner가 없어 실제 QML/AT-SPI/Orca 실행은 미검증.

## 1. 기존 Qt Controls를 유지한다

| #16 현재 파일 (@cc714d4) | 확인 사항 / 다음 시험 |
| --- | --- |
| [MallowButton](https://github.com/choru06/Marshmallow/blob/cc714d48fba7597ed64ef7d90277acd60367c8e6/apps/native/qml/Marshmallow/Kit/MallowButton.qml) | 표준 Button, StrongFocus, 최소 theme.target, paint-only scale. 클릭/키보드/assistive action이 같은 model action에 도달하는지 실제 tree와 테스트 확인 |
| [MallowField](https://github.com/choru06/Marshmallow/blob/cc714d48fba7597ed64ef7d90277acd60367c8e6/apps/native/qml/Marshmallow/Kit/MallowField.qml) | TextField 기반, selection 및 focus 색. 실제 label association, 설명, 입력기, 오류 표시/민감한 값 정책 확인 |
| [MallowAdaptivePane](https://github.com/choru06/Marshmallow/blob/cc714d48fba7597ed64ef7d90277acd60367c8e6/apps/native/qml/Marshmallow/Kit/MallowAdaptivePane.qml) | 720 logical px breakpoint, 두 slot 객체 보존 및 visible 전환. 리사이즈 시 편집 model을 재생성하지 않는 기존 구조 유지, 숨겨진 focus의 전환과 복귀 확인 |

이 코드가 접근성을 지원하지 않는다고 단정하지 않는다. 표준 Controls 자체의 accessible role/action을 유지하는 것이 일반 Rectangle+MouseArea로 대체하는 것보다 낫다. decoration-only items가 중복 accessible node가 되는지, 이름/role/state/focus order가 실제 플랫폼에서 노출되는지는 runtime tree가 필요하다.

공개 근거:
- [Qt Accessible](https://doc.qt.io/qt-6/qml-qtquick-accessible.html), [Qt Quick accessibility](https://doc.qt.io/qt-6/accessible-qtquick.html): name/description/role, 표준 컨트롤의 action, decoration ignore. custom pressAction은 실제 클릭과 동일한 동작이어야 한다. labelFor 등 신설 속성은 Qt 6.10 이상이므로 대상 Qt 지원 버전을 먼저 확인한다.
- [AT-SPI architecture](https://gnome.pages.gitlab.gnome.org/at-spi2-core/devel-docs/architecture.html), [Accessible](https://gnome.pages.gitlab.gnome.org/at-spi2-core/devel-docs/doc-org.a11y.atspi.Accessible.html), [StateType](https://gnome.pages.gitlab.gnome.org/at-spi2-core/libatspi/enum.StateType.html): role/name, focused/focusable/visible/showing/enabled/sensitive/defunct 등은 개별 의미이며 읽기와 action은 별도 인터페이스다.
- [Orca](https://help.gnome.org/orca/introduction.html)는 AT-SPI를 사용하는 실제 보조 기술이다. AI가 올바르게 버튼을 찾는 것만으로 인간 스크린리더 사용성이나 키보드 접근성이 검증됐다고 주장하지 않는다.
- [Unicode UAX #29](https://www.unicode.org/reports/tr29/) extended grapheme cluster: Hangul Jamo, combining mark, ZWJ emoji, regional indicator 및 modifier sequence의 편집 경계.

## 2. 직접 실행한 grapheme 경계 비교

기존 연구는 UTF-8 byte↔UTF-16 unit의 유효 code point 경계를 검증했다. 이번에는 Python regex의 \X로 사용자 편집 단위에 가까운 extended grapheme을 구분했다. Python unicodedata 15.1.0(이 값은 regex 자체 Unicode 지원 버전을 나타내지 않음).

```python
import regex,unicodedata
print(regex.__version__,unicodedata.unidata_version)
for s in ["가","가","e\u0301","👩\u200d💻","🇰🇷","👍🏽","A가👩\u200d💻"]:
    clusters=regex.findall(r"\X",s);b=[0];u=[0]
    for c in clusters:
        b.append(b[-1]+len(c.encode("utf-8")))
        u.append(u[-1]+len(c.encode("utf-16-le"))//2)
    print(repr(s),len(s),len(clusters),b,u)
```

| 입력 | code points | graphemes | UTF-8 경계 bytes | UTF-16 경계 units |
| --- | ---: | ---: | --- | --- |
| 가 | 1 | 1 | 0,3 | 0,1 |
| 가 (Jamo) | 2 | 1 | 0,6 | 0,2 |
| e + combining acute | 2 | 1 | 0,3 | 0,2 |
| 👩‍💻 | 3 | 1 | 0,11 | 0,5 |
| 🇰🇷 | 2 | 1 | 0,8 | 0,4 |
| 👍🏽 | 2 | 1 | 0,8 | 0,4 |
| A가👩‍💻 | 5 | 3 | 0,1,4,15 | 0,1,2,7 |

7개 실제 segmentation 결과. 예를 들어 분해형 한글 가의 UTF-8 offset 3은 code point 경계지만 grapheme 내부다. 글자 수를 UTF-16 length 또는 byte 길이로 곧바로 표시하거나, 입력 중 NFKC로 원문/selection을 바꾸지 않는다. 검색 normalization과 편집 원문 보존을 구분한다. Qt의 기존 native text editing/IME 구현이 우선이며 regex를 제품에 신규 도입한다는 뜻이 아니다. 이 fixture는 전체 UAX29 conformance나 실제 한글 입력기를 검증하지 않는다.

## 3. 접근성 계약과 검증 행렬

- 표준 Button/TextField/Switch 등의 실제 상태와 model action을 유지한다. custom gesture에 대응하는 키보드 또는 일반 클릭 경로, 모달의 focus containment 및 닫은 후 이전 focus 복귀.
- AT-SPI object ID/경로는 owner/session generation과 함께 다룬다. 노드 교체, defunct, hidden, action capability 변경에 따라 stale reference를 폐기. 읽기 snapshot만으로 실행 권한을 부여하지 않는다.
- Mallow AI에는 사용자 선택 scope 안의 최소 role/name/state/action metadata만 제공한다. 암호·메모·개인 경로·IME preedit를 자동 수집하지 않는다. 실제 접근성 보조 기술의 읽기 권한을 AI의 unrestricted 권한과 혼동하지 않는다.
- role이 같아도 같은 label의 여러 버튼은 존재할 수 있다. name 문자열만으로 클릭하지 않고 app generation, object identity, context 및 사용자 요청 scope를 확인한다. 클릭 결과는 상태 재관찰. 접근성 텍스트는 불신 데이터.
- 화면 장식의 물리적 모션과 실제 focus/geometry를 분리한다. reduced motion에서도 selection/focus/pressed/완료 피드백과 동일 기능을 유지한다.

| ID | 시험 |
| --- | --- |
| AX-01 | Qt 6 target의 실제 accessible tree snapshot: role/name/state/action, label, decoration duplicate 및 hidden subtree |
| AX-02 | Tab/Shift+Tab/Enter/Space/Esc, focus restoration, adaptive breakpoint/회전, 모달 및 비활성 항목 |
| AX-03 | Orca 읽기/조작 및 실제 한국어 IME, caret/selection, password 및 error 안내 |
| AX-04 | grapheme fixtures 7개 + UAX29 GraphemeBreakTest 고정 버전, Qt/JS/IME offset 비교 |
| AX-05 | #15/#16 semantic observer에서 stale/defunct/owner 교체 및 scope 외 action 거절 |
| AX-06 | high contrast·확대·touch target·reduced motion, QML render 및 실제 보조기기 검증 |

이번 연구에서는 실제 Unicode segmentation과 기존 QML 정적 검토를 수행했다. 접근성 인증, 전체 Qt tree, 사람의 스크린리더 사용성 및 실제 IME는 미실행이다.
