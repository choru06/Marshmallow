# Sugar Seat — 표지의 정확한 안착 경로

기준 main 1199a3e6a600bcc38a12ead63092616beeb23bd9. 64×64 radius 14, inset 6px에서 기존 수직 이동 한계 1.899px, 실제 원호 기준 최대 3.489px. 3px 레시피의 초기 일부가 clamp로 정지했다.
- 원호 교차점에서 정확한 이동 한계를 구하고 좁은 여유에는 기존 easing 전체를 비례 매핑한다. 기존 정적 inset/scale/clip, 입력면, URL 정책, reduced-motion 유지. 추가 clock/texture/mask 없음.
- 실제 production JS 함수 + 기존 및 신규 회귀 RED 3/5 → GREEN 5/5, 156052 assertions (V8 adapter). 최대 이동·네 모서리 containment·phase 단조성·invalid 입력.
- 실제 Qt Translate.y 회귀와 paired Cover Melt fixture의 mapped center 메타데이터 추가. 현 환경에 Qt/Wayland runtime 부재로 실제 픽셀/영상/프레임 검증 미완료. CI 전 draft.
