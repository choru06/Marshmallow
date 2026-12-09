# Foam Rail — 설정 조절의 물성과 취소 경계
기준 8c1df618aee53ad01af8330087ff28e29db6db86. AdjustRow의 기존 압력 clock·단면적 보존 thumb를 재사용하여 6→8px rail이 접촉에 반응하고 정확한 중심/길이/입력 영역을 유지합니다. 고대비/움직임 줄이기/숨김/비활성에서는 원래 rail. 리플·타이머·Canvas·추가 렌더 노드 없음. 포커스/비가시 상태의 장식 광택도 끕니다.

기존 cancelPointer가 pressed 중 reconcile을 예약하면 해당 reconcile은 무시됩니다. 이후 release는 pointerArmed가 false라 복구가 다시 예약되지 않아 잘못된 preview가 남을 수 있습니다. 취소 latch를 release까지 유지하여 실제 설정으로 복구하고 저장을 방지합니다. 창 hidden/minimized도 같은 presentation boundary입니다. 재표시가 취소를 되돌리지 않음.

실제 QML 함수 및 pressed handler V8 대역: 취소 후 기존 value 2/실제 1(RED) → 후보 1/실제 1(GREEN), write 0. 648 rail 수치 조합 통과. Node 회귀 및 실제 Qt Quick 취소·재조작·reduced motion 테스트 추가. Qt 실행/프레임 계측/실제 화면 검증 전 Draft. 실제 프레임 성능을 주장하지 않습니다.

## 전후 증거 재현
`tests/render_foam_rail.py`와 `foam-rail-evidence.yml`는 동일한 실제 AdjustRow QML을 base/candidate worktree에서 밝은/어두운 모드로 렌더합니다. rest/press/settled PNG, MP4, 12회 QTest dispatch/pressed readback 및 press/release 구간의 frameSwapped raw gaps, rail geometry를 수집합니다. 입력 중 값이 저장되지 않고 release 후 한 번만 저장되는지 확인합니다. 소프트웨어 offscreen이며 GPU frame time이 아닙니다. 캡처/계측을 분리했습니다. 원격 CI 미실행 상태에서 실제 산출물을 주장하지 않습니다.
