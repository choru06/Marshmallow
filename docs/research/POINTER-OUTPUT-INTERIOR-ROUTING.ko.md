# 포인터 일반 이동의 출력 경로 할당 제거

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 dispatch_pointer_motion의 unconstrained 경로는 매 이벤트에 mapped-output Vec를 만들고 relative motion이면 containment 검사, 모든 출력의 clamp 및 hypot ranking을 수행합니다. 정상 출력 내부 좌표는 clamp 결과가 원래 좌표와 정확히 같고 거리 0이므로 기존 결과와 동치입니다. #1555는 constraint region, #1594는 cursor raster, #1603은 input ownership 경계로 별도입니다.

일반 좌표는 처음 발견된 정확한 clamp에서 즉시 반환. 경계의 1/1024px inset, invalid output, overlap, gap bridging, absolute/relative의 차이는 기존 fallback 유지. absolute fallback은 Vec 없이 iterator ranking, relative gap만 snapshot. 출력 목록을 프레임 사이 캐시하지 않아 hotplug/geometry 변화에 대응. 최악 gap의 첫 scan이 추가되지만 정상 motion의 allocation 및 거리 계산 제거. Rust regression 5 layouts × 15 x × 9 y × 4 current × 2 modes=5,400개 기존 경로 비교, 첫 출력 내부 1 scan/1 visit 검증 추가. Rust compiler/GPU 미설치로 실제 테스트/벤치마크 미실행; 수치화한 latency 개선 주장은 하지 않습니다.
