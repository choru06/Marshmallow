# Sugar Dial — 접촉에 반응하는 설탕막
## 선정
공통 AdjustRow는 외관·모션 설정 등 연속 수치를 조절하는 표면입니다. 기존에는 눌림·초점 시 native Slider의 handle.width 자체가 22→26으로 변화합니다. Qt positionAt은 availableWidth - handle.width를 사용하므로 단순한 장식이 입력의 분모와 좌표까지 바꿉니다. 기존 채움 폭은 visualPosition으로 계산하여 RTL에서 반대 방향을 보여 줍니다. 이 문제를 실제 포인터 계약에서 해결하면서 브랜드 표현을 추가합니다. #917 LevelBar, #948 Segmented, #964 ListRow, #926 도구 공통 입력의 변경은 가져오지 않습니다.

## 디자인
- 마시멜로는 설탕 시럽과 젤라틴 네트워크에 기포가 분산된 연질 폼입니다. 2025년 aerated confectionery 연구의 탄성과 기포 구조를 영감으로, 접촉 시 옆으로 퍼지고 놓으면 복귀하는 형상으로 번역합니다. 투영 면적 보존은 시각적 근사이며 실제 부피나 응력 해석은 아닙니다.
- 기본 22px 실루엣, 28px 고정 native handle, 최소 48px 터치 영역. 0.95–1.20의 x 배율과 역수 y 배율. 포인터 좌표 및 키보드/접근성 로직에 장식을 연결하지 않습니다.
- 기존 MotionStyle controls 채널, press/release duration 및 Bezier, stretch를 사용합니다. 새 타이머·Canvas·ShaderEffect·레이어 캡처 없음. 스케일 변경은 시각 자식에만 적용합니다.
- 의미 있는 accent 중심부를 유지하며 가장자리에만 상단 확산광, 하단 접촉 음영을 추가합니다. Simple·고대비·투명도 줄이기·광택 및 질감 0에서 장식 제거. Reduced Motion/모션 끄기에서 형상은 정지하고 눌림 색과 기존 초점 링으로 상태 표시.
- rail 및 fill을 handle 중심의 실제 이동 구간과 일치시킵니다. RTL은 논리 position으로 채움 길이, mirrored로 출발점을 결정합니다. 기존 저장 확정·거부·취소·접근성 설명의 코드를 변경하지 않습니다.

## 참고
- https://onlinelibrary.wiley.com/doi/10.1111/jfpe.70156 — aerated confectionery gels, 2025.
- https://research.google/pubs/usability-hasnt-peaked-exploring-how-expressive-design-overcomes-the-usability-plateau/ — CHI 2026, 표현력과 사용성의 관계.
- https://developer.apple.com/design/human-interface-guidelines/motion — 입력 및 접근성에 맞는 유의미한 모션.
- https://codebrowser.dev/qt6/qtdeclarative/src/quicktemplates/qquickslider.cpp.html — positionAt의 handle 폭 계약.
- https://doc.qt.io/qt-6/qtquick-performance.html — scene graph/애니메이션 비용.

## 검증
- node --test tests/test_sugar_dial.js — 형상 경계, 면적, 입력 좌표 정적 계약.
- python3 -B tests/shell_components.py --require-runtime --suite sugar_dial --suite components — 실제 Qt 포인터·RTL·리사이즈·저장·초점·접근성·그래픽 설정.
- 독립 Wayland 세션에서 동일 설정/화면 크기/주사율로 원본과 변경본의 press→hold→drag→release→recontact를 영상으로 캡처. 60/120Hz 각각 frame-time p50/p95/p99 및 드롭 프레임, 입력 이벤트에서 첫 시각 변화까지의 지연을 비교. 고대비·저전력·동작 줄이기 및 가로/세로 화면도 확인.
- 코드 모양 검증을 실측으로 간주하지 않습니다. 실제 Qt 실행·전후 화면/영상·GPU 프레임/입력 지연은 별도 확인이 필요합니다.
