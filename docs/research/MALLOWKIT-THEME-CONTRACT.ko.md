# 공개 기술 연구 04 — MallowKit·Material You·개인화 생태계

2026-12-04 · KIT-01 / MAT-01 / EXT-01 · [상위 전략](../OS-TECHNOLOGY-STRATEGY.ko.md)
범위: Qt와 Material 공개 문서/소스, main 팔레트 및 #13 HCT 구현 정적 검토, 합성색 대비 계산. 실제 QML 렌더/디스플레이 실측 아님.

## 1. 공통 색 역할과 스타일의 책임

[Material Color Utilities HCT](https://github.com/material-foundation/material-color-utilities/blob/main/typescript/hct/hct.ts)는 CAM16 hue/chroma와 L* tone을 사용하고 sRGB에서 도달 가능한 색역에 맞춰 색을 산출한다. [Dynamic scheme](https://github.com/material-foundation/material-color-utilities/blob/main/concepts/dynamic_color_scheme.md)은 seed 색과 UI 역할을 분리한다. 즉 색 하나를 모든 컨트롤에 직접 대입하는 방식이 아니다.

[#13 cam16_hct.py @781f5aa](https://github.com/choru06/Marshmallow/blob/781f5aa5af40b6cc28fdc5e6cfc12fd444a01052/companion-shell/cam16_hct.py)는 이미 CAM16/HCT sRGB solver 및 Apache-2.0 출처를 갖고 있다. upstream 최적화 경계 solver와 달리 bounded binary search라는 차이가 명시되어 있다. 이 구현을 검토하고 재사용하며 또 다른 HCT 모듈을 만들지 않는다. 라이선스/고지 및 실제 upstream revision은 도입 검토 때 재확인한다. [AppearanceColors.js](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/AppearanceColors.js)도 이미 opaque sRGB 대비 계산을 제공하며 임의 배경 대비를 보장하지 않는다고 명시한다.

| 역할 계층 | 책임 |
| --- | --- |
| primitives | 팔레트, spacing, radius, font, duration, material parameters |
| semantic roles | window/view/card, ink/muted/accent, onAccent, error, focus, disabled, selected |
| resolved surface | 실제 불투명도, 배경/스크림/효과의 조합, 대비 및 fallback |
| component | Qt Control의 실제 focus/input/IME/Accessible role 유지 |
| user overrides | 색/질감 취향과 접근성 설정 분리, 사용자 선택 우선 |

[Qt Customizing Controls](https://doc.qt.io/qt-6/qtquickcontrols-customize.html), [QQuickStyle](https://doc.qt.io/qt-6/qquickstyle.html)는 custom style 및 Basic fallback을 설명한다. 스타일 선택은 QML Controls 로드 전에 결정해야 한다. 따라서 실행 중 테마 변경은 프로세스의 전역 style 이름을 반복 설정하기보다 기존 MallowKit 컴포넌트가 구독하는 ThemeSnapshot 변경으로 처리한다. [Qt Responsive Layouts](https://doc.qt.io/qt-6/qtquicklayouts-responsive.html)처럼 adaptive hierarchy를 사용할 경우 편집 객체/selection/IME를 보존한다. [Qt Quick accessibility](https://doc.qt.io/qt-6/accessible-qtquick.html) 메타데이터를 실제 표준 Control과 함께 유지한다. 새 QML 스타일을 모든 GTK/Electron 앱에 강제할 수는 없다.

## 2. 실제 계산: 기존 팔레트와 투명 표면의 대비

입력: main 4c5c224의 [palettes.json](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/source/palettes.json), [dark-palettes.json](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/source/dark-palettes.json) 8개 팔레트. window/view/card 3개와 black/white 배경 2종, opacity=100/96/82%, 전경 ink/muted/accent로 계산(8×3×2×3×3=432개 조합; 각 전경·opacity별 최솟값 표시). 합성은 단순 encoded-sRGB 채널 혼합 모델, 실제 QML 배경 블러·노이즈·렌더러·색 관리 결과와 다를 수 있다. 잉크·muted·accent가 텍스트로 사용되는 가정을 명시한다. [WCAG 2.2 contrast minimum](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html)의 일반 텍스트 목표 4.5:1 기준을 적용했다. WCAG 웹 표준을 네이티브 UI 설계 목표로 참고하며 전체 WCAG 준수를 주장하지 않는다.

| 팔레트 | ink 최소 (100/96/82%) | muted 최소 (100/96/82%) | accent 최소 (100/96/82%) |
| --- | --- | --- | --- |
| Cream day | 10.116 / 9.269 / 6.658 | 5.053 / 4.631 / 3.326 | 5.806 / 5.320 / 3.821 |
| Strawberry day | 10.251 / 9.394 / 6.754 | 5.122 / 4.694 / 3.374 | 5.790 / 5.306 / 3.815 |
| Lavender day | 9.878 / 9.054 / 6.512 | 4.830 / 4.427 / 3.184 | 5.846 / 5.358 / 3.854 |
| Mint day | 8.925 / 8.179 / 5.877 | 4.848 / 4.443 / 3.193 | 5.339 / 4.893 / 3.516 |
| Strawberry night | 11.714 / 10.374 / 6.590 | 7.278 / 6.445 / 4.094 | 7.225 / 6.399 / 4.064 |
| Cream night | 11.048 / 9.778 / 6.256 | 7.019 / 6.211 / 3.974 | 7.920 / 7.009 / 4.484 |
| Lavender night | 10.781 / 9.539 / 6.113 | 7.055 / 6.242 / 4.000 | 7.131 / 6.309 / 4.043 |
| Mint night | 10.311 / 9.129 / 5.907 | 6.887 / 6.097 / 3.945 | 7.348 / 6.505 / 4.209 |

실행한 JS 산식과 동일한 재현 예(저장소 root에서 Node):

```js
const fs = require("node:fs");
const rgb = h => [1,3,5].map(i=>parseInt(h.slice(i,i+2),16)/255);
const lum = v => v.map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4)
                  .reduce((a,x,i)=>a+x*[.2126,.7152,.0722][i],0);
const contrast=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
for(const file of ["source/palettes.json","source/dark-palettes.json"])
 for(const [name,p] of Object.entries(JSON.parse(fs.readFileSync(file,"utf8"))))
  for(const role of ["ink","muted","accent"]){
   const ratios=[1,.96,.82].map(alpha=>Math.min(...["window","view","card"]
     .flatMap(s=>[0,1].map(bg=>contrast(rgb(p[role]),
       rgb(p[s]).map(v=>v*alpha+bg*(1-alpha)))))));
   console.log(file,name,role,ratios.map(v=>v.toFixed(3)));
  }
```

**결과:** 100%에서는 24개 역할/팔레트 조합의 최솟값이 모두 4.5 이상이었다. 82%에서는 ink 8개는 통과하지만 muted/accent 16개는 모두 4.5 미만이었다. 96%에서도 Lavender/Mint day muted가 목표 미달이다. 숫자는 표시용 반올림, 실제 판정은 원래 값으로 한다. 실제 화면에서 해당 텍스트가 투명 표면에 그대로 그려지는지 확인하지 않았으므로 현재 제품의 결함으로 단정하지 않는다.

**도입:** HCT 추천 색의 gamut/role 계산 뒤 opaque contrast뿐 아니라 지원되는 표면 조합에 대해 실제 resolved contrast를 확인한다. 본문 대비를 보호하는 최소 불투명 backing/scrim, role별 ink fallback, 효과 강도 제한을 우선. 사용자 배경 전체 픽셀을 지속 수집하지 않는다. 배경을 알 수 없거나 renderer unsupported면 가독성을 보장할 수 있는 불투명/대비 안전 표면으로 돌아간다. 주야간, hover/pressed/focus/error/disabled, 125/150/200% 및 실제 효과를 후속 QML 픽셀/시각 테스트한다.

## 3. Candy Store의 최소 패키지 계약

main [SettingsSchema.js](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/SettingsSchema.js)는 schemaVersion 5, profileVersion 1, material/effect/role 목록 및 외형 profile 키, 사용자 행동·접근성 키 보존을 이미 정의한다. 공유 manifest는 새로운 설정 schema가 아니라 기존 profile을 담는 제한된 컨테이너로 시작한다.

- v1 manifest: packageId, version, kind(theme/motion/icon/wallpaper), min/max compatible API, author/license, file entries(size, sha256), profile payload. 서명된 배포 메타데이터와 content hash는 구분. 알 수 없는 필드와 duplicate ID 거부.
- 초기 v1은 선언형 데이터/검증된 로컬 정적 자산만 허용. 실행 QML/JS, shader source, Python, shell, remote asset URL, symlink, executable file, 자동 등록은 금지. 안전하지 않은 SVG는 기존 #8/#10 검증 경로로 거부. 폰트·이미지도 크기 및 유형 제한.
- 사용자가 실제 적용 범위/추가 파일/권한·라이선스/이전 상태를 확인한 뒤 적용. 실패는 원래 설정을 유지하고, safe mode에서는 확장을 전부 비활성화한 기본 테마로 실행. accessibility·메모·위젯·로그·계정은 공유 파일에 포함되지 않는다.
- [Flatpak manifest](https://docs.flatpak.org/en/latest/manifests.html) / [sandbox permissions](https://docs.flatpak.org/en/latest/sandbox-permissions.html)의 최소 권한 설계를 참고한다. 추후 실행 코드 확장은 별도 app/process 및 OS-level sandbox, 제한된 IPC와 사용자 권한으로 분리. 서명이 있다고 임의 코드를 셸 프로세스에서 신뢰 실행하지 않는다.

## 4. 구현 티켓

| ID | 작업 | 검증 |
| --- | --- | --- |
| KIT-C01 | ThemeSnapshot version/generation | MallowKit/Quickshell 동일 토큰, 빠른 갱신, rollback, 구버전 앱 fallback |
| KIT-C02 | 공용 역할 + 대비 안전 backing | 위 432개 모델 계산, 실제 QML 픽셀·색 관리·사용자 배경 A/B |
| KIT-C03 | HCT role palette | #13 기존 solver 재사용; upstream 참조색 gamut/톤/대비 수치 비교, 색상 라이선스 |
| KIT-C04 | adaptive UI와 접근성 | 화면 resize에서 문서/IME/선택 보존, 키보드/스크린리더/축소 모션 |
| EXT-C01 | declarative theme package | schema·path·size·hash·SVG·취소·데이터 보존, 기존 설정 profile과 호환 |
| EXT-C02 | 공유 스토어 검증 | 서명/만료/버전/철회 및 실행 코드 별도 권한; 출시 전 보안 리뷰 |

공개 소스와 실제 팔레트 기반 모델 비교는 수행했다. 실제 HCT 구현 실행, 화면 픽셀 대비 실측, 앱 스타일 hot-reload, 패키지 설치 및 sandbox는 미실행이다.

## 탭의 조작 표면 일관성 — Sugar Tab Material

MallowTabButton의 쉬고 있는 비선택 상태는 카드색 대신 네이티브 host의 대비 해결된 controlSurface와 controlMaterial을 사용한다. MallowButton과 같은 MallowMaterialSurface를 공유하며 효과 강도는 기존 controlFxOpacity와 GPU 예산으로 제한한다. 카드/패널 재질은 영향을 받지 않는다. 장식·독립 효과층·로컬 배경 blur는 탭에 추가하지 않는다. 선택 seal, hover, focus, press, disabled는 기존 시맨틱 상태와 입력 기하를 유지하며 장식성 finish를 사용하지 않는다. 고대비와 절전/그래픽 정책은 기존 렌더러가 처리한다.

[Apple HIG Materials](https://developer.apple.com/design/human-interface-guidelines/materials)의 계층별 재질 선택과 [Material 3 Expressive](https://design.google/library/expressive-material-design-google-research)의 상태 구분을 적용하되, 빛나는 장식이 아니라 얇은 디저트 물성으로 조작 계층을 표현한다. [WCAG2ICT](https://www.w3.org/TR/2025/NOTE-wcag2ict-22-20251211/)의 대비/비색상 상태 구분 원칙을 참고한다.

검증: Gallery Qt 회귀는 역할 독립성, 고대비, hover/선택, 입력 크기 및 키보드 활성화를 검사한다. 기존 native-apps tactile-evidence는 밝음/어두움에서 같은 역할을 교체한 전후 PNG와 고대비 PNG 및 12회 동기식 테마 해석·readback 표본을 기록한다. 이는 GPU 시간이나 실제 화면 접근성 준수를 보장하지 않는다.
