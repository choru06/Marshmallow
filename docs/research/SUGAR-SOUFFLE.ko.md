# Sugar Soufflé — 손끝에 남는 공기층

## 선택과 연구

기준 main: 16a4d8c568bd56edc8df0052e80f53591b2b710f (Wave 5B 통합).
기존 Sugar Grip/Foam/Capsule은 공용 컨트롤을 이미 다루므로 이번에는 중복 재설계하지 않는다.
저장소의 실제 Qt 부품 안내 렌더인 art/Desktop-Widgets.png 및 art/Beginner-Guide.png를 확인했다.
이는 과거 예시 상태의 렌더이며 기준 커밋을 새로 실행한 화면은 아니다.
#1524는 EmptyStateCard 레이아웃을 대상으로 하므로 이 변경은 그 템플릿을 수정하지 않는다.

- [Apple, Meet Liquid Glass (WWDC25)](https://developer.apple.com/videos/play/wwdc2025/219/): 손끝을 시작점으로 재질이 반응하고 접근성 설정에 따라 탄성을 제거하는 원리를 참고했다. 유리의 굴절·투명함을 복제하지 않는다.
- [Google, Usability Hasn’t Peaked (CHI 2026)](https://research.google/pubs/usability-hasnt-peaked-exploring-how-expressive-design-overcomes-the-usability-plateau/): 크기·모양·모션·색상의 표현력은 과제의 주목성과 정서에 맞추어야 한다. 해당 실험 수치를 Marshmallow의 성과로 전용하지 않는다.
- [Characterizing the Mechanical and Rheological Properties of Aerated Confectionery Gels](https://doi.org/10.1111/jfpe.70156): 마시멜로는 젤라틴 망에 공기와 당 시럽이 들어 있는 부드러운 고체 거품이다.
- [Effects of gelatine type and concentration on the shelf-life stability and quality of marshmallows](https://academic.oup.com/ijfst/article/43/9/1699/7864814): 공기 함량·수분·경도는 재질에 영향을 준다.

## 안무

오늘 카드의 76×60 마스코트에만 명시적 입력을 추가한다. 다른 길잡이/상태 마스코트는
동일한 재질 개선을 받지만 접근성 트리와 입력을 변경하지 않는다. 실제 기분, 타이머,
알림 및 카드 레이아웃은 변경하지 않는다.

- 직접 누름: 독립된 접촉 phase가 기존 호흡·점프의 phase와 합성된다. 다른 동작을 중단할 때
  현재 그려진 phase를 보존하고 자연스럽게 접촉으로 이동한다.
- 일반 레시피 stretch=0.035에서 접촉 depth=0.119, y=0.881, x≈1.117. 최대 단독 눌림
  14%; 기존 0.7–1.35 높이 및 4% 면적 손실 경계를 유지한다. 물성에서 영감을 얻은
  정규화된 UI 모델이며 실제 음식의 실측 계수가 아니다.
- 손을 떼면 기존 release 곡선으로 복원한다. 빠른 탭/Enter의 단발성 압축, Space의
  유지 접촉, drag-out/cancel, 다시 누르기의 재목표화를 구분한다.
- 기존 완료 점프는 release 시간을 늘리지 않고 하강과 착지의 제한된 압축으로 나눈다.
  overshoot=0에서는 착지 압축이 없다.
- 고정된 접촉 그림자에 넓은 반그림자를 추가하고, 광택은 작은 넓은 왕관 빛으로 표현한다.
  완전 불투명·고대비·단순 렌더링에서는 새 장식을 숨기며 gloss/texture=0을 존중한다.
- 움직임 줄이기에서는 눈을 감는 정적 피드백만 제공한다. 실제 상태와 다른 성공 표정을
  만들지 않는다. 가려짐, 크기, 정책 변경 후 이전 접촉을 이어받지 않는다.
- 새 셰이더, 블러, 레이어 FBO, 이미지 자산, 포인터 추적 타이머, 무한 애니메이션 없음.
  추가한 그래픽 사각형 2개와 opt-in Loader의 입력 객체만 사용한다. 실제 프레임 비용은
  아직 측정되지 않았으므로 비용이 없다고 주장하지 않는다.

## 검증 범위

실제 원격 MascotExpression.js 및 tests/test_mascot_expression.js의 테스트 본문을 V8에서
직접 평가했다. Node 전체 runner가 아니라 동일 테스트 본문의 equal/ok assertion 어댑터다.

- 기존 코드 4 통과 / 신규 4 실패(두 물성 단언 및 두 새 함수 부재).
- 수정 코드 8/8 통과, 87,164 assertion 실행.
- Qt Quick Test 추가: 고정 hit plane, 기존 mood, mouse/real touch, Enter/Space, 짧은 탭,
  중단 연속성, 정책 폐기, 가려짐, drag-out, 호흡 복귀, 착지와 그래픽 폴백.
- 현재 작업 환경에서 GitHub git checkout DNS 실패, Qt/PySide6 및 Wayland 런타임 없음.
  따라서 QML 테스트와 실제 전후 렌더 및 CI 성공을 로컬에서 주장하지 않는다.

## 재현 및 제출 게이트

~~~sh
node --test tests/test_mascot_expression.js
python3 -B tests/shell_components.py --require-runtime --suite ambient_motion --suite widgets
python3 -B tests/test_sugar_evidence.py
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -B tests/render_sugar_souffle.py --repo /path/to/baseline --output-dir /tmp/souffle/baseline
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -B tests/render_sugar_souffle.py --repo /path/to/candidate --candidate --output-dir /tmp/souffle/candidate
~~~

새 paired evidence CI는 동일한 실제 Mascot QML을 기준/후보 소스에 연결하여 light/dark/reduced
각각 원래 크기와 2배 확대, 정지/눌림/복원 PNG, MP4, 타이밍 JSON 및 QML 진단을 저장한다.
원래 크기는 카드 형태의 견본이며 실제 전체 WidgetBoard 화면은 아니다.
캡처 비용은 타이밍 패스에서 제외한다. 입력은 QTest dispatch+소유권 확인이며 기준은 입력
버튼이 없어 해당 지표를 null로 남긴다. frameSwapped 간격은 GPU 시간이나 물리 input-to-photon
값이 아니다. CI와 실제 Wayland/기기 검증은 별도 게이트이며 결과 확인 전 Draft를 유지한다.
