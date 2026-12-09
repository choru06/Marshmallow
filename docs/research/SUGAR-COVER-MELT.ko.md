# Sugar Cover Melt — 표지가 녹아드는 연속적인 인지

기준 `ea85ec5a15775cec6fbdb750ffbe4d824bf0d967`. 미디어 카드와 펼친 진행 중인 일의 공통 MediaArtwork. 기존 #1663의 compact slot 레이아웃 및 ArtworkGeometry.js에는 손대지 않는다.

## 개선
기존 Image.Ready 시 placeholder를 먼저 숨기고 이미지의 불투명도를 0부터 시작해 순간적으로 빈 표면이 나타날 수 있었다. 새 코드는 하나의 효과 위상 t를 실제 이미지(t)와 레코드 placeholder(1−t²)가 공유한다. 동일 위치의 불투명 픽셀 두 층에 한해 합성 alpha 최솟값 23/27; 임의 이미지의 투명 픽셀이나 전체 화면의 대비 보장은 아니다. 이미지가 준비되지 않으면 placeholder 1, image 0. 준비 후 fade 정책이 없으면 즉시 image 1, placeholder 0. 기존 공간 이동/스케일/소스 검증/보안/접근성 이름은 유지한다. 새 타이머·Canvas·셰이더·레이어 없음.

고대비와 투명도 줄이기에서는 cross-dissolve를 생략하고 장식 레코드도 불투명 glyph로 대체한다. 모션 레시피 변경·숨김·이미지 제거 시 이전 위상은 정리한다. 기존 이미지 sourceSize/URL 정책은 변경하지 않는다.

## 검증
- 실제 Node v22.16.0에서 신규 순수 JS 테스트 2/2, failure/skip 0. 로컬 Git blob SHA-1: production `2057ffcc06269edd1eb6df84e6bdf1869496ee00`, test `119573d1011def59c33eaca305b0efa2b39aea16`. 원격 게시 후 동일 해시 대조.
- 독립 Qt Quick suite에서 실제 로컬 SVG 준비, 중첩 위상, 비활성화, 고대비, 투명도 줄이기, 모션 끔의 상태를 검증한다. Qt 실행은 아직 미확인.
- 기존 정적 캡처와 로컬 Node 검증을 GPU/실제 세션의 시각·성능 증거로 간주하지 않는다.

## paired evidence

동일한 64px 실제 MediaArtwork에 결정적인 로컬 SVG를 제공하여 기준/후보를 라이트/다크에서 기록한다. missing/settled PNG, 40fps 실제 grab 영상, 각 grab의 준비 상태와 실제 두 layer opacity, 별도 pass에서 source assignment→Ready readback, frameSwapped 간격과 원시 표본을 기록한다. 입력 지연이 아닌 로컬 소스 준비 측정이며 5ms polling/cache 포함. CI와 QML 경고 확인 전에는 시각 또는 성능 통과로 간주하지 않는다.
