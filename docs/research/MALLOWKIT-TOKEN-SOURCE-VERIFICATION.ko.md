# 공개 기술 연구 41 — 실제 MallowKit 디자인 토큰 및 semantic role 검증

2026-12-04 · KIT-C01/C02/C04 · [테마 계약](MALLOWKIT-THEME-CONTRACT.ko.md)
Linux 6.18.64, Python 3.13.5. #16 고정 head cc714d48fba7597ed64ef7d90277acd60367c8e6의 [apps/native/core.py](https://github.com/choru06/Marshmallow/blob/cc714d48fba7597ed64ef7d90277acd60367c8e6/apps/native/core.py) 및 source의 실제 JSON 3개를 조회하여 임시 checkout에 재현했다. git hash-object 일치:
- core.py cdf10fc477c9415b2ab142644f6e32e66dfa57e9
- design.json e15ec6807b6f8cfe6ac18450eecb855223c92f85
- palettes.json d4914576f91b5842a84b921e7898e44e3eec9899
- dark-palettes.json 752382ba002a906c3a164f9ea6bfe6504f49fa4c

## 실제 실행

theme_snapshot()은 version=1, 7개 색 role, onAccent, radius, reducedMotion, target, type/spacing/motion token을 생성한다. 실제 4 flavours × 2 dark × 3 radius(8/16/40) × 2 reduced_motion = 48개 정상 조합에서 radius/reducedMotion/target=48/version=1 일치. 추가 radius 7/41/bool, dark=1, reduced_motion=1, 알 수 없는 flavour의 6개 거부 모두 ValueError. 합계 54개 기대 판정 일치.

각 8개 기본 palette에서 **window/view/card/tint**의 최저 대비를 계산했다. 기존 연구 04와 달리 tint를 포함한다. onAccent는 accent와의 직접 대비다.

| palette | ink 최소 | muted 최소 | onAccent / accent |
| --- | ---: | ---: | ---: |
| Strawberry day | 8.337 | 4.165 | 6.595 |
| Strawberry night | 8.611 | 5.350 | 11.257 |
| Cream day | 8.300 | 4.146 | 6.448 |
| Cream night | 8.134 | 5.167 | 13.104 |
| Lavender day | 8.254 | 4.036 | 6.742 |
| Lavender night | 7.945 | 5.199 | 11.974 |
| Mint day | 7.710 | 4.188 | 6.004 |
| Mint night | 7.857 | 5.248 | 13.175 |

모든 ink와 onAccent 조합이 일반 텍스트 4.5:1 목표 이상. day의 muted 최저 4개는 tint를 포함할 때 4.5 미만이다. 실제 컴포넌트가 해당 색을 그 배경 위 일반 텍스트로 쓰는지, opacity 및 contrast fallback은 아직 QML에서 실측하지 않았다. 제품 접근성 결함 또는 WCAG 전체 준수를 단정하지 않는다.

```python
from apps.native.core import theme_snapshot,FLAVOURS,contrast
n=0
for f in FLAVOURS:
    for d in [False,True]:
        t=theme_snapshot(f,d)
        print(f,d,round(min(contrast(t['ink'],t[k]) for k in ['window','view','card','tint']),3),
              round(min(contrast(t['muted'],t[k]) for k in ['window','view','card','tint']),3),
              round(contrast(t['onAccent'],t['accent']),3))
        for r in [8,16,40]:
            for reduced in [False,True]:
                x=theme_snapshot(f,d,r,reduced)
                assert x['radius']==r and x['reducedMotion']==reduced and x['target']==48 and x['version']==1
                n+=1
assert n==48
for kw in [dict(radius=7),dict(radius=41),dict(radius=True),dict(dark=1),
           dict(reduced_motion=1),dict(flavour='missing')]:
    try:theme_snapshot(**kw);raise AssertionError
    except ValueError:pass
```

## MallowKit / Shell 계약

[host.py @cc714d4](https://github.com/choru06/Marshmallow/blob/cc714d48fba7597ed64ef7d90277acd60367c8e6/apps/native/host.py)는 AppHost에서 theme_snapshot을 소유하고 selectTheme 성공·변경 시 themeChanged를 emit하며 fontFamily를 추가한다. CalculatorHost는 별도 상태/lease timer. 기존 SettingsSchema profileVersion 및 외형 설정과 native ThemeSnapshot.version은 같은 숫자라는 이유만으로 호환되는 스키마가 아니다. common adapter가 지원 role을 명시하고 unknown 값을 안전하게 fallback하도록 설계. native 앱별 실행 프로필/사용자 접근성/데이터와 외형을 분리한다.

[Qt QQuickStyle](https://doc.qt.io/qt-6/qquickstyle.html)는 QML 로드 전에 style 선택을 요구한다. live appearance update는 현재 ThemeSnapshot와 notify 구조를 유지한다. [libadwaita adaptive layouts](https://gnome.pages.gitlab.gnome.org/libadwaita/doc/main/adaptive-layouts.html)의 breakpoint 및 collapsed split view는 크기에 따라 탐색/콘텐츠 표현을 바꾸는 참고 사례다. 기존 [MallowAdaptivePane](https://github.com/choru06/Marshmallow/blob/cc714d48fba7597ed64ef7d90277acd60367c8e6/apps/native/qml/Marshmallow/Kit/MallowAdaptivePane.qml)의 객체 보존·720px 전환을 그대로 살리고, 사용자 선택/IME/focus 및 이전 화면 복귀를 명시한다. 타 toolkit 스타일을 모든 앱에 강제하지 않는다. libcosmic 실제 소스 세부 비교는 아직 남아 있다.

KIT-T01: snapshot version/SettingsSchema mapping, color role/대비 fixture 54개 및 이전 테스트 중복 확인.
KIT-T02: 실제 MallowButton/Field/Tab/Dialog의 tint/muted 조합, hover/pressed/disabled/focus 및 최소 target 검증; 필요한 곳에 ink/onTint 등 role 도입.
KIT-T03: adaptive breakpoint 양쪽에서 동일 편집 객체 및 focus, IME, 키보드/스크린리더, Qt versions 확인.
KIT-T04: native 앱·shell의 테마 변경 propagation 및 사용자별/앱별 profile 경계.

원본 pure Python 및 JSON의 실제 실행을 확인했으나 PySide6, QML 렌더, libadwaita/libcosmic 런타임은 미실행.
