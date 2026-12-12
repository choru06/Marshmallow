.pragma library

var timelineAxes = ["x", "y", "scale", "rotation", "opacity"];

// These are original combinations of familiar interaction qualities, not full
// operating-system recreations. A base supplies timing; a dessert supplies feel.
var bases = [
    { id: "house", label: "마시멜로", description: "부드러운 눌림과 짧은 탄성 복귀를 가진 기본 리듬" },
    { id: "apple", label: "Apple에서 영감", description: "연속적인 감속과 절제된 탄성을 참고한 리듬" },
    { id: "material", label: "Material에서 영감", description: "빠른 시작과 명확한 도착을 참고한 리듬" },
    { id: "oneui", label: "One UI에서 영감", description: "여유 있는 전환과 둥근 복귀를 참고한 리듬" },
    { id: "fluent", label: "Fluent에서 영감", description: "간결한 거리와 빠른 피드백을 참고한 리듬" }
];

var desserts = [
    { id: "marshmallow", label: "마시멜로", description: "폭신하게 눌리고 부드럽게 제자리로" },
    { id: "pudding", label: "푸딩", description: "묵직한 눌림 뒤에 남는 둥근 흔들림" },
    { id: "jelly", label: "젤리", description: "가벼운 늘어남과 선명한 탄성" },
    { id: "caramel", label: "캐러멜", description: "천천히 흐르고 길게 감속하는 질감" },
    { id: "macaron", label: "마카롱", description: "작고 또렷한 눌림과 짧은 마무리" },
    { id: "sorbet", label: "소르베", description: "가볍게 미끄러지고 빠르게 멈추는 질감" },
    { id: "souffle", label: "수플레", description: "공기처럼 떠오르는 느긋한 움직임" },
    { id: "mochi", label: "모찌", description: "쫀득한 눌림과 길게 이어지는 복귀" }
];

var controls = [
    { key: "speed", label: "전체 속도", description: "높을수록 모든 전환이 빨라집니다.", min: 0.5, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "전체" },
    { key: "motionStrength", label: "움직임 세기", description: "이동, 눌림, 늘어남의 크기를 함께 조절합니다.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "전체" },
    { key: "motionDistance", label: "이동 거리", description: "패널과 카드가 들어오는 기본 거리입니다.", min: 0, max: 48, step: 2, defaultValue: 12, unit: "px", group: "전체" },
    { key: "elasticity", label: "탄성", description: "도착점 너머로 되튀는 크기입니다.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "질감" },
    { key: "damping", label: "감쇠", description: "높을수록 흔들림이 작고 빠르게 가라앉습니다.", min: 0, max: 1, step: 0.05, defaultValue: 0.35, unit: "", group: "질감" },
    { key: "stretch", label: "늘어남", description: "눌림과 진입 중 크기 변형을 조절합니다.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "질감" },
    { key: "pressDepth", label: "눌림 깊이", description: "컨트롤을 누를 때 내려가는 깊이입니다.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "질감" },
    { key: "follow", label: "손끝 따라오기", description: "누른 컨트롤 안에서 내용이 손끝을 따르는 양입니다.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "질감" },
    { key: "opacity", label: "페이드 세기", description: "낮을수록 투명도 변화가 작아집니다.", min: 0, max: 1, step: 0.05, defaultValue: 1, unit: "", group: "전환" },
    { key: "stagger", label: "차례로 나타나기", description: "앱 카드 사이의 간격입니다. 전체 대기는 180ms 이하입니다.", min: 0, max: 60, step: 5, defaultValue: 18, unit: "ms", group: "전환" },
    { key: "gestureMass", label: "기계 스프링 질량", description: "기계 스프링 모델에서 높은 값은 더 느리고 묵직한 움직임입니다.", min: 0.5, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 물리" },
    { key: "gestureStiffness", label: "기계 스프링 강성", description: "기계 스프링 모델에서 높은 값은 더 빠른 복원력을 제공합니다.", min: 0.5, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 물리" },
    { key: "timelineXValue1", label: "가로 이동 키 1", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 0.28, unit: "", group: "가로 이동 트랙" },
    { key: "timelineXValue2", label: "가로 이동 키 2", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 0.75, unit: "", group: "가로 이동 트랙" },
    { key: "timelineXValue3", label: "가로 이동 키 3", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.04, unit: "", group: "가로 이동 트랙" },
    { key: "timelineXValue4", label: "가로 이동 키 4", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.02, unit: "", group: "가로 이동 트랙" },
    { key: "timelineXValue5", label: "가로 이동 키 5", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.005, unit: "", group: "가로 이동 트랙" },
    { key: "timelineXValue6", label: "가로 이동 키 6", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1, unit: "", group: "가로 이동 트랙" },
    { key: "timelineYValue1", label: "세로 이동 키 1", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 0.28, unit: "", group: "세로 이동 트랙" },
    { key: "timelineYValue2", label: "세로 이동 키 2", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 0.75, unit: "", group: "세로 이동 트랙" },
    { key: "timelineYValue3", label: "세로 이동 키 3", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.04, unit: "", group: "세로 이동 트랙" },
    { key: "timelineYValue4", label: "세로 이동 키 4", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.02, unit: "", group: "세로 이동 트랙" },
    { key: "timelineYValue5", label: "세로 이동 키 5", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.005, unit: "", group: "세로 이동 트랙" },
    { key: "timelineYValue6", label: "세로 이동 키 6", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1, unit: "", group: "세로 이동 트랙" },
    { key: "timelineScaleValue1", label: "크기 키 1", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 0.28, unit: "", group: "크기 트랙" },
    { key: "timelineScaleValue2", label: "크기 키 2", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 0.75, unit: "", group: "크기 트랙" },
    { key: "timelineScaleValue3", label: "크기 키 3", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.04, unit: "", group: "크기 트랙" },
    { key: "timelineScaleValue4", label: "크기 키 4", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.02, unit: "", group: "크기 트랙" },
    { key: "timelineScaleValue5", label: "크기 키 5", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.005, unit: "", group: "크기 트랙" },
    { key: "timelineScaleValue6", label: "크기 키 6", description: "공통 시간축의 독립 위치 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1, unit: "", group: "크기 트랙" },
    { key: "timelineXCount", label: "가로 이동 키 개수", description: "독립 시간축의 내부 키 개수입니다.", min: 1, max: 6, step: 1, defaultValue: 3, unit: "", group: "가로 이동 트랙" },
    { key: "timelineXTime1", label: "가로 이동 키 1 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.22, unit: "", group: "가로 이동 트랙" },
    { key: "timelineXTime2", label: "가로 이동 키 2 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.48, unit: "", group: "가로 이동 트랙" },
    { key: "timelineXTime3", label: "가로 이동 키 3 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.76, unit: "", group: "가로 이동 트랙" },
    { key: "timelineXTime4", label: "가로 이동 키 4 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.84, unit: "", group: "가로 이동 트랙" },
    { key: "timelineXTime5", label: "가로 이동 키 5 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.91, unit: "", group: "가로 이동 트랙" },
    { key: "timelineXTime6", label: "가로 이동 키 6 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.96, unit: "", group: "가로 이동 트랙" },
    { key: "timelineYCount", label: "세로 이동 키 개수", description: "독립 시간축의 내부 키 개수입니다.", min: 1, max: 6, step: 1, defaultValue: 3, unit: "", group: "세로 이동 트랙" },
    { key: "timelineYTime1", label: "세로 이동 키 1 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.22, unit: "", group: "세로 이동 트랙" },
    { key: "timelineYTime2", label: "세로 이동 키 2 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.48, unit: "", group: "세로 이동 트랙" },
    { key: "timelineYTime3", label: "세로 이동 키 3 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.76, unit: "", group: "세로 이동 트랙" },
    { key: "timelineYTime4", label: "세로 이동 키 4 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.84, unit: "", group: "세로 이동 트랙" },
    { key: "timelineYTime5", label: "세로 이동 키 5 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.91, unit: "", group: "세로 이동 트랙" },
    { key: "timelineYTime6", label: "세로 이동 키 6 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.96, unit: "", group: "세로 이동 트랙" },
    { key: "timelineScaleCount", label: "크기 키 개수", description: "독립 시간축의 내부 키 개수입니다.", min: 1, max: 6, step: 1, defaultValue: 3, unit: "", group: "크기 트랙" },
    { key: "timelineScaleTime1", label: "크기 키 1 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.22, unit: "", group: "크기 트랙" },
    { key: "timelineScaleTime2", label: "크기 키 2 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.48, unit: "", group: "크기 트랙" },
    { key: "timelineScaleTime3", label: "크기 키 3 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.76, unit: "", group: "크기 트랙" },
    { key: "timelineScaleTime4", label: "크기 키 4 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.84, unit: "", group: "크기 트랙" },
    { key: "timelineScaleTime5", label: "크기 키 5 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.91, unit: "", group: "크기 트랙" },
    { key: "timelineScaleTime6", label: "크기 키 6 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.96, unit: "", group: "크기 트랙" },
    { key: "timelineRotationCount", label: "회전 키 개수", description: "독립 시간축의 내부 키 개수입니다.", min: 1, max: 6, step: 1, defaultValue: 3, unit: "", group: "회전 트랙" },
    { key: "timelineRotationTime1", label: "회전 키 1 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.22, unit: "", group: "회전 트랙" },
    { key: "timelineRotationTime2", label: "회전 키 2 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.48, unit: "", group: "회전 트랙" },
    { key: "timelineRotationTime3", label: "회전 키 3 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.76, unit: "", group: "회전 트랙" },
    { key: "timelineRotationTime4", label: "회전 키 4 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.84, unit: "", group: "회전 트랙" },
    { key: "timelineRotationTime5", label: "회전 키 5 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.91, unit: "", group: "회전 트랙" },
    { key: "timelineRotationTime6", label: "회전 키 6 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.96, unit: "", group: "회전 트랙" },
    { key: "timelineOpacityCount", label: "불투명도 키 개수", description: "독립 시간축의 내부 키 개수입니다.", min: 1, max: 6, step: 1, defaultValue: 3, unit: "", group: "불투명도 트랙" },
    { key: "timelineOpacityTime1", label: "불투명도 키 1 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.22, unit: "", group: "불투명도 트랙" },
    { key: "timelineOpacityTime2", label: "불투명도 키 2 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.48, unit: "", group: "불투명도 트랙" },
    { key: "timelineOpacityTime3", label: "불투명도 키 3 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.76, unit: "", group: "불투명도 트랙" },
    { key: "timelineOpacityTime4", label: "불투명도 키 4 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.84, unit: "", group: "불투명도 트랙" },
    { key: "timelineOpacityTime5", label: "불투명도 키 5 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.91, unit: "", group: "불투명도 트랙" },
    { key: "timelineOpacityTime6", label: "불투명도 키 6 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.96, unit: "", group: "불투명도 트랙" },
    { key: "timelineEntryRotation", label: "견본 시작 회전각", description: "스튜디오 진입 회전각입니다. 실제 셸 입력 마스크는 회전하지 않습니다.", min: -8, max: 8, step: 0.5, defaultValue: 0, unit: "°", group: "다중 키프레임" },
    { key: "timelineRotationValue1", label: "회전 키 1", description: "견본 회전 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 0.28, unit: "", group: "회전 트랙" },
    { key: "timelineRotationValue2", label: "회전 키 2", description: "견본 회전 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 0.75, unit: "", group: "회전 트랙" },
    { key: "timelineRotationValue3", label: "회전 키 3", description: "견본 회전 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.04, unit: "", group: "회전 트랙" },
    { key: "timelineRotationValue4", label: "회전 키 4", description: "견본 회전 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.02, unit: "", group: "회전 트랙" },
    { key: "timelineRotationValue5", label: "회전 키 5", description: "견본 회전 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.005, unit: "", group: "회전 트랙" },
    { key: "timelineRotationValue6", label: "회전 키 6", description: "견본 회전 값입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1, unit: "", group: "회전 트랙" },
    { key: "timelineOpacityValue1", label: "불투명도 키 1", description: "0–1 단조 페이드 값입니다.", min: 0, max: 1, step: 0.01, defaultValue: 0.525448, unit: "", group: "불투명도 트랙" },
    { key: "timelineOpacityValue2", label: "불투명도 키 2", description: "0–1 단조 페이드 값입니다.", min: 0, max: 1, step: 0.01, defaultValue: 0.859392, unit: "", group: "불투명도 트랙" },
    { key: "timelineOpacityValue3", label: "불투명도 키 3", description: "0–1 단조 페이드 값입니다.", min: 0, max: 1, step: 0.01, defaultValue: 0.986176, unit: "", group: "불투명도 트랙" },
    { key: "timelineOpacityValue4", label: "불투명도 키 4", description: "0–1 단조 페이드 값입니다.", min: 0, max: 1, step: 0.01, defaultValue: 0.995904, unit: "", group: "불투명도 트랙" },
    { key: "timelineOpacityValue5", label: "불투명도 키 5", description: "0–1 단조 페이드 값입니다.", min: 0, max: 1, step: 0.01, defaultValue: 0.999271, unit: "", group: "불투명도 트랙" },
    { key: "timelineOpacityValue6", label: "불투명도 키 6", description: "0–1 단조 페이드 값입니다.", min: 0, max: 1, step: 0.01, defaultValue: 0.999936, unit: "", group: "불투명도 트랙" },
    { key: "timelineCount", label: "내부 키 개수", description: "1–6개 내부 키프레임. 시작·끝은 고정합니다.", min: 1, max: 6, step: 1, defaultValue: 3, unit: "", group: "다중 키프레임" },
    { key: "timelineTime1", label: "키 1 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.22, unit: "", group: "다중 키프레임" },
    { key: "timelineValue1", label: "키 1 · 위치", description: "정규화된 위치입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 0.28, unit: "", group: "다중 키프레임" },
    { key: "timelineTime2", label: "키 2 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.48, unit: "", group: "다중 키프레임" },
    { key: "timelineValue2", label: "키 2 · 위치", description: "정규화된 위치입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 0.75, unit: "", group: "다중 키프레임" },
    { key: "timelineTime3", label: "키 3 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.76, unit: "", group: "다중 키프레임" },
    { key: "timelineValue3", label: "키 3 · 위치", description: "정규화된 위치입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.04, unit: "", group: "다중 키프레임" },
    { key: "timelineTime4", label: "키 4 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.84, unit: "", group: "다중 키프레임" },
    { key: "timelineValue4", label: "키 4 · 위치", description: "정규화된 위치입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.02, unit: "", group: "다중 키프레임" },
    { key: "timelineTime5", label: "키 5 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.91, unit: "", group: "다중 키프레임" },
    { key: "timelineValue5", label: "키 5 · 위치", description: "정규화된 위치입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.005, unit: "", group: "다중 키프레임" },
    { key: "timelineTime6", label: "키 6 · 시간", description: "이웃 키와 최소 0.04 간격을 유지합니다.", min: 0.04, max: 0.96, step: 0.01, defaultValue: 0.96, unit: "", group: "다중 키프레임" },
    { key: "timelineValue6", label: "키 6 · 위치", description: "정규화된 위치입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1, unit: "", group: "다중 키프레임" },
    { key: "keyframeTime1", label: "키프레임 1 · 시간", description: "첫 내부 키프레임의 시간입니다.", min: 0.1, max: 0.45, step: 0.01, defaultValue: 0.25, unit: "", group: "키프레임" },
    { key: "keyframeValue1", label: "키프레임 1 · 위치", description: "첫 내부 키프레임의 위치입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 0.45, unit: "", group: "키프레임" },
    { key: "keyframeTime2", label: "키프레임 2 · 시간", description: "두 번째 내부 키프레임의 시간입니다.", min: 0.55, max: 0.9, step: 0.01, defaultValue: 0.7, unit: "", group: "키프레임" },
    { key: "keyframeValue2", label: "키프레임 2 · 위치", description: "두 번째 내부 키프레임의 위치입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1.05, unit: "", group: "키프레임" },
    { key: "curveX1", label: "제어점 1 · 시간", description: "첫 제어점의 정규화 시간(0–1). 두 시간 제어점은 순서대로 제한됩니다.", min: 0, max: 1, step: 0.01, defaultValue: 0.22, unit: "", group: "사용자 곡선" },
    { key: "curveY1", label: "제어점 1 · 위치", description: "첫 제어점의 위치. 음수는 뒤로 당기는 준비 동작입니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 0.7, unit: "", group: "사용자 곡선" },
    { key: "curveX2", label: "제어점 2 · 시간", description: "두 번째 제어점의 정규화 시간(0–1).", min: 0, max: 1, step: 0.01, defaultValue: 0.28, unit: "", group: "사용자 곡선" },
    { key: "curveY2", label: "제어점 2 · 위치", description: "두 번째 제어점의 위치. 1 초과는 제한된 오버슈트를 허용합니다.", min: -0.3, max: 1.3, step: 0.01, defaultValue: 1, unit: "", group: "사용자 곡선" },
    { key: "gestureNonlinearDamping", label: "비선형 속도 감쇠", description: "기계 스프링에서 빠른 움직임에 추가 감쇠를 적용합니다. 0이면 기존 해석적 모델입니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "제스처 물리" },
    { key: "gestureHorizontalSpring", label: "가로축 반동", description: "다축 전환의 X 좌표 반동 배수입니다.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "축별 물리" },
    { key: "gestureVerticalSpring", label: "세로축 반동", description: "다축 전환의 Y 좌표 반동 배수입니다.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "축별 물리" },
    { key: "gestureScaleSpring", label: "크기 반동", description: "다축 전환의 크기 반동 배수입니다.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "축별 물리" },
    { key: "gestureRotationSpring", label: "회전축 반동", description: "두 손가락 실험실의 회전축 반동 배수입니다.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "축별 물리" },
    { key: "pinchRebound", label: "두 손가락 탄성 복귀", description: "두 손가락 견본의 안전 범위 안에서 탄성 복귀를 혼합합니다. 0이면 기존 단조 복귀입니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "축별 물리" },
    { key: "gestureDampingRatio", label: "기계 스프링 감쇠비", description: "1 미만 진동, 1 임계 감쇠, 1 초과 과감쇠. 기계 스프링 모델에서 사용합니다.", min: 0.1, max: 1.6, step: 0.05, defaultValue: 0.65, unit: "", group: "제스처 물리" },
    { key: "pressRipple", label: "터치 리플", description: "누른 위치에서 표면 안쪽으로 퍼지는 가벼운 파동입니다. 0이면 꺼집니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "질감" },
    { key: "surfaceGlass", label: "독·패널 GPU 유리 표면", description: "기존 배경 블러 위의 유리 가장자리 반사와 얇은 광학 광택입니다. 화면 캡처 없이 표시합니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "질감" },
    { key: "glassRefraction", label: "GPU 유리 굴절 실험", description: "실제 견본 내부의 배경 텍스처를 굴절시키는 선택형 유리 렌즈입니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "질감" },
    { key: "surfaceMotionBlur", label: "독·패널 GPU 잔상", description: "실제 독과 패널 이동의 짧은 외곽 잔상입니다. 기존 그림자 영역에서만 GPU로 표시합니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "질감" },
    { key: "motionBlur", label: "GPU 모션 블러 실험", description: "움직이는 견본 외곽의 짧은 방향성 잔상을 속도에 따라 표시합니다. 셰이더가 준비된 GPU에서만 적용됩니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "질감" },
    { key: "liquidBridge", label: "GPU 액체 연결 실험", description: "스와이프 견본과 출발점을 부드러운 메타볼로 연결합니다. 셰이더가 준비된 GPU에서만 적용됩니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "질감" },
    { key: "gestureParallax", label: "레이어 패럴랙스", description: "패널 제목·알림 아이콘·견본 장식이 제스처 방향에 살짝 지연되어 따라옵니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "질감" },
    { key: "gestureElevation", label: "제스처 그림자", description: "독과 패널을 움직이면 깊이와 그림자가 변합니다. 0이면 고정 그림자입니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "질감" },
    { key: "sheetSharedElement", label: "호출 위치 연결", description: "독 버튼·상단 칩에서 패널로 이어지는 표면 모핑입니다. 0이면 기존 전환입니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "전환" },
    { key: "sheetBackPreview", label: "뒤로가기 미리보기", description: "패널 뒤에서 이전 페이지가 드러나는 정도입니다. 0이면 기존 방식입니다.", min: 0, max: 1, step: 0.05, defaultValue: 0.8, unit: "", group: "제스처 물리" },
    { key: "widgetReflow", label: "위젯 재배치 모션", description: "위젯 순서와 배치 변경에서 기존 위치부터 자연스럽게 이동합니다. 0이면 즉시 배치합니다.", min: 0, max: 1, step: 0.05, defaultValue: 1, unit: "", group: "전환" },
    { key: "notificationExpandReveal", label: "알림 펼침 효과", description: "긴 본문을 펼칠 때 추가 줄이 드러나는 정도입니다. 0이면 즉시 표시됩니다.", min: 0, max: 1, step: 0.05, defaultValue: 0.75, unit: "", group: "전환" },
    { key: "transitionMomentum", label: "전환 관성 인계", description: "일반 독·패널 전환의 방향을 바꿀 때 현재 위치와 속도를 이어받습니다. 0이면 기존 곡선으로 다시 시작합니다.", min: 0, max: 1, step: 0.05, defaultValue: 1, unit: "", group: "전환" },
    { key: "islandMorphMomentum", label: "아일랜드 관성 모핑", description: "크기가 연속 변경될 때 현재 속도를 새 목표에 인계합니다. 0은 기존 전환입니다.", min: 0, max: 1, step: 0.05, defaultValue: 1, unit: "", group: "전환" },
    { key: "islandContentBlend", label: "아일랜드 콘텐츠 연결", description: "접힘·펼침 콘텐츠의 교차 페이드 및 레이어 이동 정도입니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "전환" },
    { key: "gestureVelocityDeformation", label: "속도 연동 변형", description: "알림 및 견본에서 이동 속도에 따라 늘어남을 더합니다. 정지하면 원래 모양으로 돌아갑니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "제스처 물리" },
    { key: "gestureDeformation", label: "당김 형태 변형", description: "알림과 스와이프 견본의 이동 방향 늘어남 및 수직 압축. 0이면 꺼집니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "제스처 물리" },
    { key: "gestureMomentum", label: "제스처 관성 전달", description: "손을 놓는 순간의 속도를 복귀와 퇴장에 얼마나 전달할지 조절합니다.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 물리" },
    { key: "gestureSpring", label: "제스처 반동", description: "복귀 시 탄성 진동의 크기입니다. 0이면 단조롭게 정착합니다.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 물리" },
    { key: "springFrequency", label: "스프링 진동수", description: "물리 곡선의 진동 간격입니다. 높을수록 짧은 간격으로 되튑니다.", min: 0.5, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 물리" },
    { key: "gestureCollision", label: "경계 충돌 반발", description: "복귀 중 이동 한계에 닿을 때 운동량을 제한적으로 반사합니다. 0이면 기존 복귀입니다.", min: 0, max: 0.8, step: 0.05, defaultValue: 0, unit: "", group: "제스처 물리" },
    { key: "gestureBoundarySoftness", label: "경계 부드러움", description: "독·패널·앱 목록에서 이동 한계에 가까워질수록 속도를 부드럽게 줄입니다. 0은 기존 고정 경계입니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "제스처 물리" },
    { key: "gestureResistance", label: "당김 저항", description: "완료 거리를 넘은 움직임을 고무줄처럼 부드럽게 제한합니다. 0이면 선형입니다.", min: 0, max: 2, step: 0.1, defaultValue: 0.4, unit: "×", group: "제스처 물리" },
    { key: "gestureSettleFactor", label: "제스처 정착 시간", description: "손을 놓은 뒤의 이동 시간만 조절합니다. 제스처 판정에는 영향을 주지 않습니다.", min: 0.5, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 물리" },
    { key: "gestureDistanceSensitivity", label: "스와이프 거리 민감도", description: "높을수록 짧은 이동에서 실행합니다. 실제 입력 판정을 조절하며 모션을 꺼도 적용됩니다.", min: 0.75, max: 1.5, step: 0.05, defaultValue: 1, unit: "×", group: "제스처 입력" },
    { key: "pinchZoom", label: "핀치 확대 반응", description: "멀티터치 실험실의 확대·축소 반응입니다.", min: 0, max: 1, step: 0.05, defaultValue: 1, unit: "", group: "멀티터치" },
    { key: "pinchTwist", label: "핀치 회전 반응", description: "멀티터치 실험실의 회전 반응입니다.", min: 0, max: 1, step: 0.05, defaultValue: 1, unit: "", group: "멀티터치" },
    { key: "pinchPan", label: "핀치 이동 반응", description: "멀티터치 실험실의 두 손가락 이동 반응입니다.", min: 0, max: 1, step: 0.05, defaultValue: 1, unit: "", group: "멀티터치" },
    { key: "sheetPairSensitivity", label: "두 손가락 감도", description: "오므리기·벌리기의 절대/상대 거리 판정입니다. 높을수록 짧은 이동에서 판정됩니다. 움직임 끄기와 독립입니다.", min: 0.75, max: 1.5, step: 0.05, defaultValue: 1, unit: "×", group: "제스처 입력" },
    { key: "sheetThreeSensitivity", label: "세 손가락 감도", description: "세 손가락의 평균 및 개별 수평 이동 거리입니다. 높을수록 짧은 이동에서 판정됩니다. 움직임 끄기와 독립입니다.", min: 0.75, max: 1.5, step: 0.05, defaultValue: 1, unit: "×", group: "제스처 입력" },
    { key: "sheetCornerSensitivity", label: "모서리 감도", description: "안쪽 위 대각선의 각 축 이동 거리입니다. 높을수록 짧은 이동에서 판정됩니다. 움직임 끄기와 독립입니다.", min: 0.75, max: 1.5, step: 0.05, defaultValue: 1, unit: "×", group: "제스처 입력" },
    { key: "gestureTouchDistanceFactor", label: "터치 거리 배수", description: "터치스크린의 거리 민감도를 전역 값과 곱합니다.", min: 0.75, max: 1.5, step: 0.05, defaultValue: 1, unit: "×", group: "제스처 입력" },
    { key: "gestureTouchFlickFactor", label: "터치 플릭 배수", description: "터치스크린의 플릭 민감도를 전역 값과 곱합니다.", min: 0.75, max: 1.5, step: 0.05, defaultValue: 1, unit: "×", group: "제스처 입력" },
    { key: "gestureTouchpadDistanceFactor", label: "터치패드 거리 배수", description: "Qt가 터치패드로 보고한 입력의 거리 민감도 배수입니다.", min: 0.75, max: 1.5, step: 0.05, defaultValue: 1, unit: "×", group: "제스처 입력" },
    { key: "gestureTouchpadFlickFactor", label: "터치패드 플릭 배수", description: "Qt가 터치패드로 보고한 입력의 플릭 민감도 배수입니다.", min: 0.75, max: 1.5, step: 0.05, defaultValue: 1, unit: "×", group: "제스처 입력" },
    { key: "gestureHoldDuration", label: "스와이프 후 유지 확인", description: "0이면 기존 동작. 완료 거리를 넘은 뒤 지정 시간만큼 유지해야 실행합니다.", min: 0, max: 350, step: 25, defaultValue: 0, unit: "ms", group: "제스처 입력" },
    { key: "gestureFlickSensitivity", label: "플릭 속도 민감도", description: "높을수록 낮은 속도에서 플릭 실행 및 반대 방향 취소가 판정됩니다. 시각적 속도 필터와 별개입니다.", min: 0.75, max: 1.5, step: 0.05, defaultValue: 1, unit: "×", group: "제스처 입력" },
    { key: "gestureVelocitySmoothing", label: "속도 필터 시간", description: "시각적 관성의 속도 필터입니다. 낮을수록 손끝 반응이 빠르고 높을수록 흔들림이 줄어듭니다. 실제 실행 판정은 그대로입니다.", min: 8, max: 80, step: 4, defaultValue: 32, unit: "ms", group: "제스처 물리" },
    { key: "gestureDistanceTiming", label: "거리 연동 시간", description: "짧은 복귀는 빠르게, 긴 이동은 여유 있게 정착합니다. 0이면 기존 시간입니다.", min: 0, max: 1, step: 0.05, defaultValue: 0, unit: "", group: "제스처 물리" },
    { key: "gestureVelocityTiming", label: "속도 연동 시간", description: "목표로 빠르게 움직일수록 정착 시간을 줄입니다. 0이면 정해진 시간을 유지합니다.", min: 0, max: 1, step: 0.05, defaultValue: 0.35, unit: "", group: "제스처 물리" },
    { key: "gestureExitFactor", label: "제스처 퇴장 시간", description: "스와이프로 닫을 때의 이동 시간을 별도로 조절합니다.", min: 0.5, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 물리" },
    { key: "dockGestureSpring", label: "독 반동", description: "이 영역의 제스처 반동에만 적용하는 배수.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 영역별" },
    { key: "dockGestureResistance", label: "독 당김 저항", description: "이 영역의 제스처 당김 저항에만 적용하는 배수.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 영역별" },
    { key: "sheetGestureSpring", label: "패널 반동", description: "이 영역의 제스처 반동에만 적용하는 배수.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 영역별" },
    { key: "sheetGestureResistance", label: "패널 당김 저항", description: "이 영역의 제스처 당김 저항에만 적용하는 배수.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 영역별" },
    { key: "launcherGestureSpring", label: "앱 목록 반동", description: "이 영역의 제스처 반동에만 적용하는 배수.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 영역별" },
    { key: "launcherGestureResistance", label: "앱 목록 당김 저항", description: "이 영역의 제스처 당김 저항에만 적용하는 배수.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 영역별" },
    { key: "notificationsGestureSpring", label: "알림 반동", description: "이 영역의 제스처 반동에만 적용하는 배수.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 영역별" },
    { key: "notificationsGestureResistance", label: "알림 당김 저항", description: "이 영역의 제스처 당김 저항에만 적용하는 배수.", min: 0, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "제스처 영역별" },
    { key: "controlsFactor", label: "컨트롤 전환 시간", description: "버튼, 선택 표시와 슬라이더의 전환 시간입니다.", min: 0.5, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "영역별" },
    { key: "dockFactor", label: "독 전환 시간", description: "독의 표시와 숨김 전환 시간입니다.", min: 0.5, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "영역별" },
    { key: "sheetFactor", label: "패널 전환 시간", description: "패널과 내부 페이지의 전환 시간입니다.", min: 0.5, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "영역별" },
    { key: "launcherFactor", label: "앱 목록 전환 시간", description: "카테고리, 앱 카드와 메뉴의 전환 시간입니다.", min: 0.5, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "영역별" },
    { key: "notificationsFactor", label: "알림 전환 시간", description: "알림의 진입, 복귀와 닫기 시간입니다. 표시 시간은 바뀌지 않습니다.", min: 0.5, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "영역별" },
    { key: "ambientFactor", label: "섬·마스코트 전환 시간", description: "섬과 마스코트의 전환 및 장식 동작 주기입니다.", min: 0.5, max: 2, step: 0.1, defaultValue: 1, unit: "×", group: "영역별" }
];

var choices = [
    { key: "timelineXTiming", label: "가로 이동 시간축", options: [{ id: "auto", label: "공통 시간" }, { id: "independent", label: "독립 시간" }] },
    { key: "timelineYTiming", label: "세로 이동 시간축", options: [{ id: "auto", label: "공통 시간" }, { id: "independent", label: "독립 시간" }] },
    { key: "timelineScaleTiming", label: "크기 시간축", options: [{ id: "auto", label: "공통 시간" }, { id: "independent", label: "독립 시간" }] },
    { key: "timelineRotationTiming", label: "회전 시간축", options: [{ id: "auto", label: "공통 시간" }, { id: "independent", label: "독립 시간" }] },
    { key: "timelineOpacityTiming", label: "불투명도 시간축", options: [{ id: "auto", label: "공통 시간" }, { id: "independent", label: "독립 시간" }] },
    { key: "timelineRotationMode", label: "회전 트랙", options: [{ id: "auto", label: "공통 곡선" }, { id: "independent", label: "독립 곡선" }] },
    { key: "timelineOpacityMode", label: "불투명도 트랙", options: [{ id: "auto", label: "기본 페이드" }, { id: "independent", label: "독립 곡선" }] },
    { key: "dockWindowAnchor", label: "실제 창 전환 연결", options: [{ id: "auto", label: "기존 동작" }, { id: "on", label: "독 아이콘 기준" }] },
    { key: "timelineXMode", label: "가로 이동 트랙", options: [{ id: "auto", label: "공통 곡선" }, { id: "independent", label: "독립 곡선" }] },
    { key: "timelineYMode", label: "세로 이동 트랙", options: [{ id: "auto", label: "공통 곡선" }, { id: "independent", label: "독립 곡선" }] },
    { key: "timelineScaleMode", label: "크기 트랙", options: [{ id: "auto", label: "공통 곡선" }, { id: "independent", label: "독립 곡선" }] },
    { key: "sheetContactMode", label: "패널 다중 손가락 모드", options: [
        { id: "auto", label: "두 손가락 (기본)" }, { id: "three", label: "세 손가락 스와이프" },
        { id: "corner", label: "모서리 대각선" }
    ] },
    { key: "sheetCornerAction", label: "패널 모서리 대각선", options: [
        { id: "auto", label: "사용 안 함" }, { id: "close", label: "패널 닫기" },
        { id: "back", label: "뒤로가기" }, { id: "apps", label: "앱 보관함" },
        { id: "windows", label: "열린 창" }, { id: "controls", label: "제어 센터" }
    ] },
    { key: "sheetThreeLeftAction", label: "패널 세 손가락 왼쪽", options: [
        { id: "auto", label: "사용 안 함" }, { id: "close", label: "패널 닫기" },
        { id: "back", label: "뒤로가기" }, { id: "apps", label: "앱 보관함" },
        { id: "windows", label: "열린 창" }, { id: "controls", label: "제어 센터" }
    ] },
    { key: "sheetThreeRightAction", label: "패널 세 손가락 오른쪽", options: [
        { id: "auto", label: "사용 안 함" }, { id: "close", label: "패널 닫기" },
        { id: "back", label: "뒤로가기" }, { id: "apps", label: "앱 보관함" },
        { id: "windows", label: "열린 창" }, { id: "controls", label: "제어 센터" }
    ] },
    { key: "sheetPinchInAction", label: "패널 두 손가락 오므리기", options: [
        { id: "auto", label: "사용 안 함" }, { id: "close", label: "패널 닫기" },
        { id: "back", label: "뒤로가기" }
    ] },
    { key: "sheetPinchOutAction", label: "패널 두 손가락 벌리기", options: [
        { id: "auto", label: "사용 안 함" }, { id: "apps", label: "앱 보관함" },
        { id: "controls", label: "제어 센터" }
    ] },
    { key: "dockSwipeUpAction", label: "독 위쪽 스와이프 동작", options: [
        { id: "auto", label: "앱 보관함 (기본)" }, { id: "windows", label: "열린 창" },
        { id: "controls", label: "제어 센터" }, { id: "workspacePrevious", label: "이전 작업 공간" },
        { id: "workspaceNext", label: "다음 작업 공간" }, { id: "none", label: "동작 없음" }
    ] },
    { key: "dockSwipeDownAction", label: "독 아래쪽 스와이프 동작", options: [
        { id: "auto", label: "독 숨기기 (기본)" }, { id: "apps", label: "앱 보관함" },
        { id: "windows", label: "열린 창" }, { id: "controls", label: "제어 센터" },
        { id: "workspacePrevious", label: "이전 작업 공간" }, { id: "workspaceNext", label: "다음 작업 공간" },
        { id: "none", label: "동작 없음" }
    ] },
    { key: "motionQuality", label: "모션 품질", options: [
        { id: "auto", label: "표준" }, { id: "economy", label: "절전" }
    ] },
    { key: "curve", label: "움직임 곡선", options: [
        { id: "auto", label: "조합에 맞게" }, { id: "smooth", label: "부드럽게" },
        { id: "spring", label: "탄성 있게" }, { id: "snappy", label: "또렷하게" },
        { id: "physics", label: "물리 스프링" }, { id: "custom", label: "직접 편집" }, { id: "keyframes", label: "키프레임" }, { id: "timeline", label: "다중 키프레임" }
    ] },
    { key: "gestureSpringModel", label: "제스처 스프링 모델", options: [
        { id: "auto", label: "기존 레시피" }, { id: "mechanical", label: "질량·강성" }
    ] },
    { key: "entryStyle", label: "나타나는 방식", options: [
        { id: "auto", label: "조합에 맞게" }, { id: "rise", label: "떠오르기" },
        { id: "slide", label: "옆에서" }, { id: "zoom", label: "커지기" }, { id: "fade", label: "최소 움직임" }
    ] },
    { key: "exitStyle", label: "사라지는 방식", options: [
        { id: "auto", label: "조합에 맞게" }, { id: "sink", label: "내려가기" },
        { id: "slide", label: "옆으로" }, { id: "shrink", label: "작아지기" }, { id: "fade", label: "최소 움직임" }
    ] }
];

var baseRecipes = {
    house: { times: [90, 280, 320, 180, 220, 160, 1900], bounce: 0.75, travel: 1, press: 1, follow: 1, scale: 1, ambient: 1, stagger: 1, curve: [0.22, 0.7, 0.28, 1] },
    apple: { times: [85, 330, 380, 220, 310, 180, 2300], bounce: 0.6, travel: 0.9, press: 0.8, follow: 0.9, scale: 0.85, ambient: 0.7, stagger: 0.8, curve: [0.2, 0.82, 0.28, 1] },
    material: { times: [80, 240, 340, 170, 240, 150, 2100], bounce: 0.3, travel: 1.15, press: 0.8, follow: 0.65, scale: 0.75, ambient: 0.75, stagger: 1.15, curve: [0.18, 0, 0.08, 1] },
    // Samsung's published basic interpolator is the starting point; dessert
    // overshoot and all durations remain our own adjustable interpretation.
    // https://developer.samsung.com/one-ui/motion/basic.html
    oneui: { times: [100, 360, 400, 230, 320, 190, 2400], bounce: 0.8, travel: 1.05, press: 1.1, follow: 1, scale: 1.1, ambient: 0.9, stagger: 1.1, curve: [0.22, 0.25, 0, 1] },
    fluent: { times: [70, 220, 260, 150, 200, 130, 2200], bounce: 0.15, travel: 0.75, press: 0.65, follow: 0.5, scale: 0.55, ambient: 0.5, stagger: 0.65, curve: [0.16, 0.9, 0.3, 1] }
};

var dessertRecipes = {
    marshmallow: { time: 1, release: 1, bounce: 1, travel: 1, press: 1, follow: 1, scale: 1, ambient: 1, stagger: 1, entry: "rise", exit: "sink" },
    pudding: { time: 1.12, release: 1.12, bounce: 1.4, travel: 0.9, press: 1.2, follow: 0.75, scale: 1.25, ambient: 1.1, stagger: 1.05, entry: "zoom", exit: "shrink" },
    jelly: { time: 0.92, release: 1.05, bounce: 1.85, travel: 1.1, press: 1.25, follow: 1.25, scale: 1.7, ambient: 1.4, stagger: 0.85, entry: "zoom", exit: "shrink" },
    caramel: { time: 1.24, release: 1.15, bounce: 0.25, travel: 0.95, press: 0.85, follow: 0.8, scale: 0.55, ambient: 0.55, stagger: 1.25, entry: "slide", exit: "slide" },
    macaron: { time: 0.82, release: 0.9, bounce: 0.45, travel: 0.8, press: 0.8, follow: 0.55, scale: 0.65, ambient: 0.45, stagger: 0.7, entry: "zoom", exit: "shrink" },
    sorbet: { time: 0.76, release: 0.85, bounce: 0.1, travel: 0.7, press: 0.6, follow: 0.45, scale: 0.3, ambient: 0.3, stagger: 0.55, entry: "slide", exit: "slide" },
    souffle: { time: 1.18, release: 1.1, bounce: 0.65, travel: 1.3, press: 0.65, follow: 0.9, scale: 0.8, ambient: 1.2, stagger: 1.2, entry: "rise", exit: "sink" },
    mochi: { time: 1.08, release: 1.32, bounce: 1.1, travel: 0.85, press: 1.4, follow: 1.3, scale: 1.5, ambient: 0.85, stagger: 1.1, entry: "rise", exit: "shrink" }
};

var roles = ["press", "release", "enter", "exit", "settle", "fade", "ambient"];
var channels = ["controls", "dock", "sheet", "launcher", "notifications", "ambient"];

function record(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}

function bounded(value, fallback, low, high) {
    return typeof value === "number" && Number.isFinite(value) ? Math.max(low, Math.min(high, value)) : fallback;
}

function known(list, id, fallback) {
    return list.some(function(item) { return item.id === id; }) ? id : fallback;
}

// The declarative definitions are static. Recipe resolution repeatedly reads
// them for every surface, so avoid scanning all 161 controls for each value.
var controlDefinitions = Object.create(null);
var choiceDefinitions = Object.create(null);
controls.forEach(function(item) { controlDefinitions[item.key] = item; });
choices.forEach(function(item) { choiceDefinitions[item.key] = item; });

function definition(key) {
    return typeof key === "string" ? controlDefinitions[key] : undefined;
}

function choiceDefinition(key) {
    return typeof key === "string" ? choiceDefinitions[key] : undefined;
}

// Three controls remain top-level for compatibility with existing files.
var persistedControls = controls.filter(function(item) {
    return ["speed", "motionStrength", "motionDistance"].indexOf(item.key) === -1;
});

function normalizeOverrides(input) {
    var result = {};
    if (!record(input)) return result;
    for (var i = 0; i < persistedControls.length; i++) {
        var item = persistedControls[i];
        var raw = input[item.key];
        if (raw === undefined) continue;
        var value = bounded(raw, item.defaultValue, item.min, item.max);
        if (value !== item.defaultValue) result[item.key] = value;
    }
    for (var i = 0; i < choices.length; i++) {
        var item = choices[i];
        var raw = input[item.key];
        if (raw === undefined) continue;
        var value = known(item.options, raw, "auto");
        if (value !== "auto") result[item.key] = value;
    }
    if (input.ambientEnabled === false) result.ambientEnabled = false;
    // Preserve the effective ordered control points in saved/shared recipes.
    if (result.curveX1 !== undefined || result.curveX2 !== undefined) {
        var first = result.curveX1 === undefined ? 0.22 : result.curveX1;
        var second = result.curveX2 === undefined ? 0.28 : result.curveX2;
        if (first > second) {
            if (second === 0.22) delete result.curveX1; else result.curveX1 = second;
            if (first === 0.28) delete result.curveX2; else result.curveX2 = first;
        }
    }
    // Canonicalize active timeline times together. Round in integer
    // hundredths to avoid floating-point gaps just below the minimum.
    if (Object.keys(result).some(function(key) { return /^timeline/.test(key); })) {
        var handles = timelineHandles({motionOverrides: result});
        var count = handles.length / 2;
        if (count === 3) delete result.timelineCount; else result.timelineCount = count;
        for (var i = 0; i < count; i++) {
            var key = "timelineTime" + (i+1);
            if (handles[2*i] === definition(key).defaultValue) delete result[key];
            else result[key] = handles[2*i];
        }
        timelineAxes.forEach(function(axis){
            var prefix="timeline"+timelineAxisKey(axis);
            var settings={motionOverrides:result};
            if(result[prefix+"Mode"]!=="independent") {
                delete result[prefix+"Timing"];
                return;
            }
            var points=timelineTrackHandles(settings,axis);
            if(timelineDetached(settings,axis)) {
                var count=points.length/2;
                if(count===3) delete result[prefix+"Count"]; else result[prefix+"Count"]=count;
                for(var i=0;i<count;i++){
                    var key=prefix+"Time"+(i+1);
                    if(points[2*i]===definition(key).defaultValue) delete result[key];
                    else result[key]=points[2*i];
                }
            }
            if(axis==="opacity") for(var i=0;i<points.length/2;i++){
                var key=prefix+"Value"+(i+1);
                if(points[2*i+1]===definition(key).defaultValue) delete result[key];
                else result[key]=points[2*i+1];
            }
        });
    }
    return result;
}

function value(settings, key) {
    settings = settings || {};
    var item = definition(key);
    if (item) {
        var candidate = ["speed", "motionStrength", "motionDistance"].indexOf(key) !== -1
                ? settings[key] : (record(settings.motionOverrides) ? settings.motionOverrides[key] : undefined);
        if (key === "motionDistance" && candidate === undefined) candidate = settings.travel;
        var result = bounded(candidate, item.defaultValue, item.min, item.max);
        return /^timeline(?:X|Y|Scale|Rotation|Opacity)?Count$/.test(key) ? Math.round(result) : result;
    }
    var custom = record(settings.motionOverrides) ? settings.motionOverrides : {};
    if (key === "ambientEnabled") return custom.ambientEnabled !== false;
    var choice = choiceDefinition(key);
    return choice ? known(choice.options, custom[key], "auto") : undefined;
}

function recipe(settings, name) {
    settings = record(settings) ? settings : {};
    return {
        name: typeof name === "string" ? name.trim().slice(0, 40) : "",
        motionBase: known(bases, settings.motionBase, "house"),
        motionDessert: known(desserts, settings.motionDessert, "marshmallow"),
        motionOverrides: normalizeOverrides(settings.motionOverrides),
        speed: value(settings, "speed"),
        motionStrength: value(settings, "motionStrength"),
        motionDistance: value(settings, "motionDistance")
    };
}

function defaultValue(key) {
    var control = definition(key);
    if (control) return control.defaultValue;
    if (key === "ambientEnabled") return true;
    return choices.some(function(choice) { return choice.key === key; }) ? "auto" : undefined;
}

function changedControls(settings) {
    return controls.filter(function(control) { return value(settings, control.key) !== control.defaultValue; });
}

function exportRecipe(settings, name) {
    return JSON.stringify({format: "marshmallow-motion-recipe", version: 1,
        recipe: recipe(settings, typeof name === "string" && name.trim() ? name : "내 움직임")}, null, 2);
}

// Exchange only motion fields. Never accept a whole appearance profile or
// import accessibility, shell commands, files, or other user configuration.
// Unlike migration, explicit import rejects unknown or invalid values.
function importRecipe(text) {
    function fail(message) { throw new Error(message); }
    if (typeof text !== "string" || text.length > 16384 || !text.trim())
        fail("레시피 JSON은 1–16,384자여야 합니다.");
    var wrapper;
    try { wrapper = JSON.parse(text); } catch (_) { fail("올바른 레시피 JSON이 아닙니다."); }
    if (!record(wrapper) || wrapper.format !== "marshmallow-motion-recipe" || wrapper.version !== 1
        || Object.keys(wrapper).some(function(key) { return !["format", "version", "recipe"].includes(key); }))
        fail("지원하지 않는 레시피 형식 또는 버전입니다.");
    var input = wrapper.recipe;
    var allowed = ["name", "motionBase", "motionDessert", "motionOverrides", "speed", "motionStrength", "motionDistance"];
    if (!record(input) || Object.keys(input).some(function(key) { return !allowed.includes(key); })
        || !allowed.every(function(key) { return Object.prototype.hasOwnProperty.call(input, key); }))
        fail("레시피에 필요한 값이 없거나 지원하지 않는 항목이 있습니다.");
    if (typeof input.name !== "string" || !input.name.trim() || input.name.trim().length > 40
        || !bases.some(function(item) { return item.id === input.motionBase; })
        || !desserts.some(function(item) { return item.id === input.motionDessert; }) || !record(input.motionOverrides))
        fail("레시피 이름 또는 기본 조합이 올바르지 않습니다.");
    function valid(key, candidate) {
        var d = definition(key);
        if (d) return typeof candidate === "number" && Number.isFinite(candidate) && candidate >= d.min && candidate <= d.max
            && (!/^timeline(?:X|Y|Scale|Rotation|Opacity)?Count$/.test(key) || Number.isInteger(candidate));
        if (key === "ambientEnabled") return typeof candidate === "boolean";
        var c = choiceDefinition(key);
        return !!c && c.options.some(function(item) { return item.id === candidate; });
    }
    for (var key of ["speed", "motionStrength", "motionDistance"])
        if (!valid(key, input[key])) fail("범위를 벗어난 값: " + key);
    for (var key of Object.keys(input.motionOverrides)) {
        if (["speed", "motionStrength", "motionDistance"].includes(key) || !valid(key, input.motionOverrides[key]))
            fail("지원하지 않거나 범위를 벗어난 설정: " + key);
    }
    return recipe(input, input.name);
}

// The undo history and recipe application deliberately exclude accessibility,
// colour/font preferences, and the saved recipe library itself.
function snapshot(settings) {
    var result = recipe(settings, "");
    delete result.name;
    return result;
}

function normalizeRecipes(input) {
    var result = [];
    if (!Array.isArray(input)) return result;
    input.forEach(function(item) {
        if (!record(item)) return;
        var next = recipe(item, item.name);
        if (!next.name) return;
        var existing = result.findIndex(function(saved) { return saved.name === next.name; });
        if (existing >= 0) result[existing] = next;
        else if (result.length < 4) result.push(next);
    });
    return result;
}

function normalize(settings) {
    settings = record(settings) ? settings : {};
    return {
        motionSchema: 1,
        motionBase: known(bases, settings.motionBase, "house"),
        motionDessert: known(desserts, settings.motionDessert, "marshmallow"),
        motionOverrides: normalizeOverrides(settings.motionOverrides),
        motionRecipes: normalizeRecipes(settings.motionRecipes)
    };
}

function customized(settings) {
    return value(settings, "speed") !== 1 || value(settings, "motionStrength") !== 1
            || value(settings, "motionDistance") !== 12
            || Object.keys(normalizeOverrides(settings && settings.motionOverrides)).length > 0;
}

function normalizeChannel(channel) {
    if (channel === "island" || channel === "mascot") return "ambient";
    return channels.indexOf(channel) >= 0 ? channel : "controls";
}

// The profile, scaled clock and invalidation key are one immutable snapshot.
// Build it once per Config channel. A preview may supply its own duration().
function playback(theme, profile) {
    const times = {};
    for (const role of roles) {
        const atRest = role === "enter" ? profile.entryX === 0 && profile.entryY === 0 && profile.entryScale === 1
            : role === "exit" ? profile.exitX === 0 && profile.exitY === 0 && profile.exitScale === 1 : false;
        const fadeOnly = !profile.spatial || atRest;
        if (!profile.enabled || (role === "ambient" && !profile.ambient)
                || ((role === "fade" || fadeOnly) && !profile.fade)) {
            times[role] = 0;
            continue;
        }
        const raw = fadeOnly ? profile.durations.fade : profile.durations[role] || profile.durations.settle;
        const scaled = theme && typeof theme.duration === "function" ? theme.duration(raw) : raw / profile.speed;
        const maximum = profile.reduced ? 120 : fadeOnly || role === "fade" ? 400
            : role === "ambient" ? 6000 : role === "press" ? 500 : 1600;
        times[role] = Math.round(bounded(scaled, 0, 0, maximum));
    }
    return {profile, times, signature: JSON.stringify([profile, times])};
}

// Finite, analytic underdamped response, represented as cubic Hermite
// segments in Qt's BezierSpline format. No frame timer or numerical integrator.
// The last fifth smoothly removes the residual so both position and velocity
// are exactly at rest at t=1, even for a low-damping/high-frequency recipe.
function kineticCurve(initialSlope, rebound, damping, frequency) {
    var slope = bounded(initialSlope, 0, -1.5, 5);
    rebound = bounded(rebound, 0, 0, 3);
    damping = bounded(damping, 0.35, 0, 1);
    frequency = bounded(frequency, 1, 0.5, 2);
    if (rebound === 0) {
        // Monotone Hermite for exits and zero-elasticity recipes.
        return [1 / 3, Math.max(0, Math.min(3, slope)) / 3, 2 / 3, 1, 1, 1];
    }
    // At the house/marshmallow detent the first peak is ~12.6% above rest.
    // The blend keeps lighter recipes gentle and tends to zero with elasticity.
    var weight = 1 - Math.pow(1 - Math.min(1, rebound), 9);
    var decay = 4.3 + 4 * damping;
    var omega = Math.min(19, (5 + 5 * Math.sqrt(rebound)) * frequency);
    var b = (decay - slope) / omega;
    // The clamped monotone tangent is constant for all segment boundaries.
    var monotoneSlope = Math.max(0, Math.min(3, slope));
    function sample(t) {
        var c = Math.cos(omega * t), s = Math.sin(omega * t);
        var exponential = Math.exp(-decay * t);
        var residual = exponential * (c + b * s);
        var derivative = exponential * (-omega * s + b * omega * c) - decay * residual;
        var u = Math.max(0, (t - 0.8) / 0.2);
        // Quintic smootherstep has zero first AND second derivatives at
        // both ends of the taper, avoiding an acceleration kink at 80%.
        var tail = 1 - u * u * u * (10 + u * (-15 + 6 * u));
        var tailDerivative = -30 * u * u * (1 - u) * (1 - u) / 0.2;
        // The zero-bounce limit is monotone even for reversed or excessively
        // fast input. Blend its clamped tangent continuously into the true
        // signed spring tangent, rather than jumping at bounce=0.
        var monotone = t * t * (3 - 2 * t) + monotoneSlope * t * (1 - t) * (1 - t);
        var monotoneDerivative = 6 * t * (1 - t) + monotoneSlope * (1 - 4 * t + 3 * t * t);
        return [monotone * (1 - weight) + (1 - residual * tail) * weight,
                monotoneDerivative * (1 - weight) + (-derivative * tail - residual * tailDerivative) * weight];
    }
    var points = [];
    var segments = 24;
    // Adjacent Hermite segments share both the value and tangent at a knot.
    // Use the same single-sample traversal as mechanicalCurve below.
    var left = sample(0);
    for (var i = 0; i < segments; ++i) {
        var a = i / segments, z = (i + 1) / segments;
        var right = sample(z);
        var h = (z - a) / 3;
        // x is linear in each segment; y control tangents preserve C1.
        points.push(a + h, left[0] + h * left[1], z - h,
                    i === segments - 1 ? 1 : right[0] - h * right[1],
                    z, i === segments - 1 ? 1 : right[0]);
        left = right;
    }
    return points;
}

// Input velocity is in units/s of the animated property (px, scale or
// progress). The signed normalization is essential when reversing direction.
// All kineticCurve segments have linear x, so evaluating their y cubic
// requires neither root finding nor a Qt easing value-type mutation.
function sampleKinetic(points, phase) {
    if (phase <= 0) return 0;
    if (phase >= 1) return 1;
    var segments = points.length / 6;
    var position = phase * segments;
    var segment = Math.min(segments - 1, Math.floor(position));
    var t = position - segment, u = 1 - t, i = segment * 6;
    var a = segment === 0 ? 0 : points[i - 1];
    return u * u * u * a + 3 * u * u * t * points[i + 1]
            + 3 * u * t * t * points[i + 3] + t * t * t * points[i + 5];
}

// Duration adapts only to momentum toward the actual destination. This is
// dimensionless and therefore works for px, scale and reveal progress alike.
// Keep at least 55% of the configured duration; very fast input must not
// disappear in a single frame. Moving away never shortens a return.
function gestureDuration(resolved, from, to, velocity, milliseconds, role, referenceDistance) {
    var base = bounded(milliseconds, 0, 0, 1600);
    var factor = bounded(resolved.gestureSettleFactor, 1, 0.5, 2);
    if (role === "exit") factor *= bounded(resolved.gestureExitFactor, 1, 0.5, 2);
    base = Math.min(1600, base * factor);
    var delta = to - from;
    // Bounded square-root distance scaling; referenceDistance is expressed
    // in the same units as the animated property (px or reveal fraction).
    var reference = bounded(referenceDistance, 88, 0.0001, 4096);
    var distanceWeight = bounded(resolved.gestureDistanceTiming, 0, 0, 1);
    if (distanceWeight > 0 && Number.isFinite(delta)) {
        var distanceScale = bounded(Math.sqrt(Math.abs(delta) / reference), 1, 0.6, 1.6);
        base = Math.min(1600, base * (1 + distanceWeight * (distanceScale - 1)));
    }
    var ratio = Number.isFinite(delta) && Math.abs(delta) > 0.0001 && Number.isFinite(velocity)
        ? Math.min(10000, Math.max(0, (velocity / delta) * (base / 1000))) : 0;
    if (!Number.isFinite(ratio)) ratio = 0;
    var adaptation = bounded(resolved.gestureVelocityTiming, 0.35, 0, 1);
    return Math.round(base * (1 - 0.45 * adaptation * ratio / (1 + ratio)));
}

// Normalized mass-spring-damper solution for all three damping regimes.
// R'' + 2*zeta*omega*R' + omega²*R = 0; R(0)=1, R'(0)=-slope.
// Time is normalized to the finite plan, not real hardware seconds.
// Only nonlinear spring plans need numerical integration. Retain a tiny
// exact-parameter cache of their geometry; every caller owns its array.
// No quantization of the velocity, spring settings, or elapsed time.
var nonlinearCurves = (function () {
    const entries = [];
    return {
        get: function (key) {
            for (let i = entries.length - 1; i >= 0; --i) {
                const entry = entries[i];
                if (!entry.key.every((value, index) => Object.is(value, key[index]))) continue;
                if (i !== entries.length - 1) {
                    entries.splice(i, 1);
                    entries.push(entry);
                }
                return entry.points.slice();
            }
            return null;
        },
        put: function (key, points) {
            if (entries.length === 8) entries.shift();
            entries.push({key: key, points: points.slice()});
        }
    };
})();
function mechanicalCurve(initialSlope, rebound, mass, stiffness, dampingRatio, frequency, nonlinear) {
    rebound = bounded(rebound, 0, 0, 3);
    if (rebound === 0) return kineticCurve(initialSlope, 0, 0, 1);
    var m = bounded(mass, 1, 0.5, 2), k = bounded(stiffness, 1, 0.5, 2);
    var zeta = bounded(dampingRatio, 0.65, 0.1, 1.6);
    var omega = bounded(10 * bounded(frequency, 1, 0.5, 2) * Math.sqrt(k / m), 10, 2.5, 28);
    // Limit normalized input energy for very soft springs: high velocity
    // must not send the card more than its available displacement away.
    var slope = bounded(initialSlope, 0, -Math.min(1.5, omega * 0.5), Math.min(5, omega * 0.5));
    var alpha = zeta * omega;
    var extra = bounded(nonlinear, 0, 0, 1);
    var weight = Math.min(1, rebound);
    var cacheKey = extra > 0 ? [slope, weight, zeta, omega, extra] : null;
    if (cacheKey) {
        var cached = nonlinearCurves.get(cacheKey);
        if (cached) return cached;
    }
    // For nonzero extra damping, integrate the normalized residual once at
    // plan creation, not on the render thread at every frame. RK4 with 16
    // substeps per Hermite segment is deterministic and bounded for this
    // stiffness range. The force opposes velocity: v*abs(v).
    var states = null;
    if (extra > 0) {
        states = [[1, -slope]];
        var q = 1, v = -slope, dt = 1 / (24 * 16);
        var spring = -omega * omega, friction = 2 * alpha, drag = extra * 1.5;
        function force(x, speed) {
            return spring * x - friction * speed
                - drag * speed * Math.abs(speed);
        }
        for (var n = 1; n <= 24 * 16; n++) {
            var a = force(q, v);
            var b = force(q + v * dt / 2, v + a * dt / 2);
            var c = force(q + (v + a * dt / 2) * dt / 2, v + b * dt / 2);
            var d = force(q + (v + b * dt / 2) * dt, v + c * dt);
            q += dt / 6 * (v + 2 * (v + a * dt / 2) + 2 * (v + b * dt / 2) + v + c * dt);
            v += dt / 6 * (a + 2 * b + 2 * c + d);
            if (n % 16 === 0) states.push([q, v]);
        }
    }
    function sample(t) {
        var residual, derivative;
        if (states) {
            var state = states[Math.round(t * 24)];
            residual = state[0];
            derivative = state[1];
        } else if (Math.abs(zeta - 1) < 0.00001) {
            var b = omega - slope, decay = Math.exp(-omega * t);
            residual = decay * (1 + b * t);
            derivative = decay * (b - omega * (1 + b * t));
        } else if (zeta < 1) {
            var wd = omega * Math.sqrt(1 - zeta * zeta);
            var b = (alpha - slope) / wd, c = Math.cos(wd * t), s = Math.sin(wd * t);
            var decay = Math.exp(-alpha * t);
            residual = decay * (c + b * s);
            derivative = decay * wd * (-s + b * c) - alpha * residual;
        } else {
            var root = omega * Math.sqrt(zeta * zeta - 1);
            var r1 = -alpha + root, r2 = -alpha - root;
            var a = (-slope - r2) / (r1 - r2), b = 1 - a;
            var e1 = a * Math.exp(r1 * t), e2 = b * Math.exp(r2 * t);
            residual = e1 + e2;
            derivative = r1 * e1 + r2 * e2;
        }
        var u = Math.max(0, (t - 0.8) / 0.2);
        var tail = 1 - u * u * u * (10 + u * (-15 + 6 * u));
        var tailDerivative = -30 * u * u * (1 - u) * (1 - u) / 0.2;
        var monoSlope = Math.max(0, Math.min(3, slope));
        var monotone = t * t * (3 - 2 * t) + monoSlope * t * (1 - t) * (1 - t);
        var monoDerivative = 6 * t * (1 - t) + monoSlope * (1 - 4 * t + 3 * t * t);
        return [monotone * (1 - weight) + (1 - residual * tail) * weight,
            monoDerivative * (1 - weight) + (-derivative * tail - residual * tailDerivative) * weight];
    }
    var points = [], segments = 24;
    var left = sample(0);
    for (var i = 0; i < segments; ++i) {
        var a = i / segments, z = (i + 1) / segments, h = (z - a) / 3;
        var right = sample(z);
        points.push(a + h, left[0] + h * left[1], z - h,
            i === segments - 1 ? 1 : right[0] - h * right[1], z, i === segments - 1 ? 1 : right[0]);
        left = right;
    }
    if (cacheKey) nonlinearCurves.put(cacheKey, points);
    return points;
}

// Bounded area-preserving stretch; the input plane remains untransformed.
// Preview geometry is bounded independently of the commit decision.
// Fixed conservative interior of a rounded rectangle. The ring cannot
// bleed into the corners even on the software renderer, without a GPU mask.
// Erode the actual rounded rectangle, then project the contact onto that
// convex region. This is the nearest safe centre, including round corners,
// not a conservative rectangle inset from every edge.
function rippleEnvelope(width, height, radius, nx, ny) {
    var w = bounded(width, 0, 0, 16384), h = bounded(height, 0, 0, 16384);
    var hw = w / 2, hh = h / 2, half = Math.min(hw, hh);
    var corner = bounded(radius, 0, 0, half);
    var margin = 2;
    var clearance = Math.min(half, margin + Math.min(10, Math.min(w, h) * 0.12));
    var innerRadius = Math.max(0, corner - clearance);
    var coreX = Math.max(0, hw - clearance - innerRadius);
    var coreY = Math.max(0, hh - clearance - innerRadius);
    var x = bounded(nx, 0.5, 0, 1) * w - hw;
    var y = bounded(ny, 0.5, 0, 1) * h - hh;
    var px = bounded(x, 0, -coreX, coreX), py = bounded(y, 0, -coreY, coreY);
    var dx = x - px, dy = y - py, distance = Math.hypot(dx, dy);
    if (distance > innerRadius) {
        var fit = innerRadius / distance;
        x = px + dx * fit;
        y = py + dy * fit;
    }
    // Signed distance to the original rounded rectangle; the largest
    // centred circle stays a full two logical pixels inside that boundary.
    var qx = Math.abs(x) - (hw - corner), qy = Math.abs(y) - (hh - corner);
    var depth = corner - Math.hypot(Math.max(0, qx), Math.max(0, qy)) - Math.min(Math.max(qx, qy), 0);
    return {x: x + hw, y: y + hh, radius: Math.max(0, depth - margin)};
}
function rippleFromEnvelope(envelope, phase, strength) {
    var t = bounded(phase, 0, 0, 1);
    return {x: envelope.x, y: envelope.y,
        radius: envelope.radius * (1 - Math.pow(1 - t, 3)),
        opacity: 0.34 * bounded(strength, 0, 0, 1) * Math.sin(Math.PI * t)};
}
function rippleGeometry(width, height, radius, nx, ny, phase, strength) {
    return rippleFromEnvelope(rippleEnvelope(width, height, radius, nx, ny), phase, strength);
}

function gestureShadowDepth(offset, detent, strength, spatial) {
    if (!spatial || !Number.isFinite(offset)) return 1;
    var t = bounded(Math.abs(offset) / bounded(detent, 88, 1, 4096), 0, 0, 1);
    return 1 + 0.35 * bounded(strength, 0, 0, 1) * t * (2 - t);
}

// Diagnostics are the Qt animation-frame intervals, not compositor present
// timestamps. Use bounded samples and nearest-rank percentiles.
function frameSamples(samples) {
    return (Array.isArray(samples) ? samples : []).filter(function(ms) {
        return Number.isFinite(ms) && ms > 0 && ms <= 10000;
    }).slice(-240);
}
function frameStats(samples, refreshRate) {
    var hz = bounded(refreshRate, 60, 30, 360), budget = 1000 / hz;
    var valid = frameSamples(samples);
    // Four exclusive timing bands, not measured dropped frames.
    var bands = [0,0,0,0], streak = 0, longest = 0;
    valid.forEach(function(ms) {
        if (ms <= budget + 0.5) { bands[0]++; streak = 0; }
        else {
            bands[ms <= 2*budget + 0.5 ? 1 : ms <= 4*budget + 0.5 ? 2 : 3]++;
            streak++;
            longest = Math.max(longest, streak);
        }
    });
    var late = valid.length - bands[0];
    var extra = {count: valid.length, budget: budget, overBudget: late,
        overBudgetRatio: valid.length ? late / valid.length : 0, longestLateRun: longest, bands: bands};
    if (!valid.length) return Object.assign(extra, {p50:0,p95:0,p99:0,max:0,mean:0});
    var ordered = valid.slice().sort(function(a, b) { return a - b; });
    function percentile(p) { return ordered[Math.max(0, Math.ceil(p * ordered.length) - 1)]; }
    return Object.assign(extra, {p50: percentile(0.5), p95: percentile(0.95),
        p99: percentile(0.99), max: ordered[ordered.length - 1],
        mean: valid.reduce(function(sum, ms) { return sum + ms; }, 0) / valid.length});
}
// Capture a limited display context. The Screen QML attached API exposes
// dimensions and devicePixelRatio, but no measured refresh rate.
// Never read or export display name, serial, manufacturer or position.
function frameDisplayContext(width,height,dpr,renderer) {
    if(!Number.isInteger(width)||!Number.isInteger(height)||!Number.isFinite(dpr)
            ||width<1||height<1||width>16384||height>16384||dpr<0.5||dpr>8)
        return null;
    // Keep the recorded scale exact: rounding can turn different outputs into one comparison context.
    return {width:width,height:height,dpr:dpr,
        orientation:height>width?"portrait":height<width?"landscape":"square",
        renderer:["software","opengl","vulkan","metal","d3d11","d3d12"].includes(renderer)?renderer:"unknown"};
}
// Export only bounded callback intervals and enumerated capture context.
// No timestamps, coordinates, device identifiers, user options or files.
function frameReportJSON(samples, refreshRate, context) {
    var valid = frameSamples(samples);
    if (!valid.length) return "";
    var hz = bounded(refreshRate, 60, 30, 360);
    var c = context || {};
    var channel = ["dock","sheet","launcher","notifications","island"].indexOf(c.channel) >= 0 ? c.channel : "sheet";
    var source = ["drag","curve","recorded","live"].indexOf(c.source) >= 0 ? c.source : "curve";
    var report = {format: "marshmallow-frame-callback-report", version: 1,
        source: "qt-frame-animation", unit: "ms", targetHz: hz,
        context: {channel: channel, source: source, scenario: c.scenario === "exit" ? "exit" : c.scenario === "morph" ? "morph" : "settle",
            playbackRate: bounded(c.playbackRate, 1, 0.1, 2)},
        intervals: valid, statistics: frameStats(valid, hz)};
    // Optional fields extend v1 without breaking older report readers.
    var display=c.display && frameDisplayContext(c.display.width,c.display.height,c.display.dpr,c.display.renderer);
    if(display) report.context.display=display;
    if(Number.isFinite(c.captureTargetHz)) report.context.captureTargetHz=bounded(c.captureTargetHz,60,30,360);
    if(["auto","economy"].includes(c.quality)) report.context.quality=c.quality;
    if(source==="live" && ["simple","balanced","precise"].includes(c.graphicsQuality))
        report.context.graphicsQuality=c.graphicsQuality;
    if(source==="drag" && ["touch","touchpad","mouse"].includes(c.inputDevice))
        report.context.inputDevice=c.inputDevice;
    return JSON.stringify(report, null, 2);
}

function validSharedRect(rect, screenWidth, screenHeight) {
    if (!rect || ![rect.x, rect.y, rect.width, rect.height, screenWidth, screenHeight].every(Number.isFinite)
            || rect.width < 1 || rect.height < 1 || screenWidth < 1 || screenHeight < 1) return false;
    return rect.x >= 0 && rect.y >= 0 && rect.x + rect.width <= screenWidth + 1
        && rect.y + rect.height <= screenHeight + 1;
}

// Interpolate a bounded visual shell; logical panel layout and hit areas
// never resize to the source. Strength 1 starts at the exact source bounds.
function sharedElementPose(source, target, sourceRadius, targetRadius, progress, strength) {
    var p = bounded(progress, 1, 0, 1), amount = bounded(strength, 0, 0, 1);
    var mix = 1 - (1 - p) * amount;
    function lerp(a, b) { return a + (b - a) * mix; }
    var width = Math.max(0, lerp(source.width, target.width));
    var height = Math.max(0, lerp(source.height, target.height));
    var corner = bounded(lerp(sourceRadius, targetRadius), 0, 0, Math.min(width, height) / 2);
    var t = bounded((p - 0.16 * amount) / (1 - 0.16 * amount), 0, 0, 1);
    var content = amount === 0 ? 1 : t * t * (3 - 2 * t);
    return {x: lerp(source.x, target.x), y: lerp(source.y, target.y),
        width: width, height: height, radius: corner, contentOpacity: content, shellOpacity: 1 - content};
}

function backPreviewPose(offset, detent, strength) {
    var progress = bounded(Math.max(0, offset) / bounded(detent, 88, 1, 4096), 0, 0, 1);
    var amount = bounded(strength, 0.8, 0, 1);
    return {progress: progress, opacity: amount > 0 ? Math.min(1, progress * 2) : 0,
        shift: -24 * amount * (1 - progress), scale: 1 - 0.035 * amount * (1 - progress)};
}

// Bounded decorative counter-motion, no perspective transform or change
// to the interactive item. At zero displacement and speed it is exactly zero.
// Clamp the starting pose to the *new* available rectangle. A desktop
// layer-shell mask can shrink immediately; never animate outside it.
// The zoom channel is logarithmic so re-grab composes multiplicatively.
// Signed exposure distance in logical pixels. Small speed is ignored;
 // finite exposure (1/120 s) and a 24px bound keep fill cost predictable.
// The lens follows the actually painted scaled card, not its logical
// unscaled hit rectangle. Bound source resolution and optical displacement.
function glassLensGeometry(x,y,width,height,sx,sy) {
    var w=bounded(width,1,1,512), h=bounded(height,1,1,512);
    var pw=w*bounded(sx,1,0.5,1.5), ph=h*bounded(sy,1,0.5,1.5);
    return [bounded(x,0,-4096,4096)+(w-pw)/2,
        bounded(y,0,-4096,4096)+(h-ph)/2,pw,ph];
}
function glassTextureSize(width,height) {
    var w=bounded(width,1,1,4096),h=bounded(height,1,1,4096);
    var scale=Math.min(1,512/w,256/h);
    return [Math.max(1,Math.round(w*scale)),Math.max(1,Math.round(h*scale))];
}
// Bound the surface pass in estimated physical pixels, rather than
// allocating a full-screen capture texture. No render pass at strength zero.
// Conservative device-pixel estimate for a single optional surface pass.
 // Include maximum production transform scale without toggling the loader
 // on every spring sample. Unknown geometry/DPR fails closed.
function surfaceGpuBudget(width,height,dpr,scale) {
    if(![width,height,dpr,scale].every(Number.isFinite) || width<=0 || height<=0
        || dpr<=0 || scale<=0) return false;
    var ratio=Math.max(1,dpr)*Math.max(1,scale);
    return Math.ceil(width*ratio)*Math.ceil(height*ratio)<=1000000;
}
function surfaceGlassAllowed(width,height,dpr,strength,blurAvailable,scale) {
    return !!blurAvailable && bounded(strength,0,0,1)>0
        && surfaceGpuBudget(width,height,dpr,scale===undefined?1:scale);
}
function glassRefractionDistance(strength,active) {
    return active ? 18*bounded(strength,0,0,1) : 0;
}
// Directional exposure in logical pixels. Keep the entire vector in the
// already reserved shadow margin; no native geometry or texture changes.
function motionBlurVector(vx,vy,strength,active,padding) {
    if(!Number.isFinite(vx)||!Number.isFinite(vy)||!active) return [0,0];
    var speed=Math.hypot(vx,vy);
    if(!Number.isFinite(speed)||speed<=40) return [0,0];
    var length=Math.min(motionBlurDistance(speed,strength,true),Math.max(0,bounded(padding,0,0,26)-2));
    return [vx/speed*length,vy/speed*length];
}
function motionBlurDistance(velocity, strength, active) {
    if (!active || !Number.isFinite(velocity)) return 0;
    var amount = bounded(strength, 0, 0, 1);
    var length = Math.min(24, Math.max(0, Math.abs(velocity)-40) / 120) * amount;
    return velocity < 0 ? -length : length;
}

function pinchPose(anchor, scale, angle, dx, dy, zoom, twist, pan, limitX, limitY) {
    var lx = bounded(limitX, 0, 0, 48), ly = bounded(limitY, 0, 0, 48);
    var rawScale = bounded(scale, 1, 0.125, 8);
    var base = anchor || [0, 0, 0, 0];
    return [
        bounded(base[0] + bounded(dx, 0, -4096, 4096) * bounded(pan, 1, 0, 1), 0, -lx, lx),
        bounded(base[1] + bounded(dy, 0, -4096, 4096) * bounded(pan, 1, 0, 1), 0, -ly, ly),
        bounded(base[2] + Math.log(rawScale) * bounded(zoom, 1, 0, 1), 0, Math.log(0.65), Math.log(1.45)),
        bounded(base[3] + bounded(angle, 0, -720, 720) * bounded(twist, 1, 0, 1), 0, -32, 32)
    ];
}

function reflowOffset(previous, target, size, extent, strength) {
    var end = bounded(target, 0, 0, Math.max(0, extent - size));
    var start = bounded(previous, end, 0, Math.max(0, extent - size));
    return (start - end) * bounded(strength, 0, 0, 1);
}

function layerLag(offset, velocity, strength, spatial, maxShift) {
    if (!spatial || !Number.isFinite(offset)) return 0;
    var limit = bounded(maxShift, 6, 0, 8);
    var speed = bounded(velocity, 0, -4000, 4000);
    var input = offset / 90 + speed / 1200;
    return -limit * bounded(strength, 0, 0, 1) * input / (1 + Math.abs(input));
}

function gestureShape(offset, detent, strength, spatial, velocity, velocityStrength) {
    if (!spatial || !Number.isFinite(offset)) return { along: 1, cross: 1 };
    var progress = Math.min(1, Math.abs(offset) / bounded(detent, 88, 1, 4096));
    // Saturating velocity response; position-based deformation is independent.
    // Product is capped so both controls at maximum cannot distort text beyond 10%.
    var speed = Math.min(4000, Math.abs(Number.isFinite(velocity) ? velocity : 0));
    var speedWeight = speed / (speed + 650);
    var along = Math.min(1.1, 1 + 0.065 * bounded(strength, 0, 0, 1) * progress * (2 - progress)
        + 0.075 * bounded(velocityStrength, 0, 0, 1) * speedWeight);
    return { along: along, cross: 1 / along };
}

// Preserve velocity except where the bounded paint has already hit an edge.
// Fixed logical owner budget: depends on the output and configured island size,
// never on an activity's implicit content height or the current painted pose.
function islandOverlayHeight(outputHeight, topMargin, shadowPad, layoutScale) {
    var cap = Math.floor(640 * bounded(layoutScale, 1, 0.9, 1.14));
    var available = bounded(outputHeight, cap, 0, 32768)
        - bounded(topMargin, 0, 0, 32768) - bounded(shadowPad, 0, 0, 256) - 8;
    return Math.max(48, Math.min(cap, Math.floor(available)));
}

function boundedPoseVelocity(value, velocity, lower, upper) {
    if (![value, velocity, lower, upper].every(Number.isFinite) || upper < lower) return 0;
    if (value < lower || value > upper || (value <= lower && velocity < 0) || (value >= upper && velocity > 0)) return 0;
    return velocity;
}

function axisRecipe(resolved, axis) {
    var key = axis === "x" ? "gestureHorizontalSpring" : axis === "y" ? "gestureVerticalSpring"
        : axis === "scale" ? "gestureScaleSpring" : axis === "rotation" ? "gestureRotationSpring" : "";
    var factor = key ? bounded(resolved[key], 1, 0, 2) : 1;
    return factor === 1 ? resolved : Object.assign({}, resolved, {gestureSpring: resolved.gestureSpring * factor});
}

function gestureCurve(resolved, from, to, velocity, milliseconds, role) {
    var delta = to - from;
    var slope = Math.abs(delta) > 0.0001 && Number.isFinite(velocity)
            ? velocity * resolved.gestureMomentum * milliseconds / (1000 * delta) : 0;
    var rebound = role === "exit" ? 0 : resolved.overshoot * resolved.gestureSpring;
    if (resolved.curveChoice === "smooth" || resolved.curveChoice === "snappy") rebound = 0;
    if (resolved.gestureSpringModel === "mechanical" && rebound > 0)
        return mechanicalCurve(slope, rebound, resolved.gestureMass, resolved.gestureStiffness,
            resolved.gestureDampingRatio, resolved.springFrequency, resolved.gestureNonlinearDamping);
    return kineticCurve(slope, rebound, resolved.damping, resolved.springFrequency);
}

// Beyond the raw commit detent use a C1 rational rubber band. The
// derivative (gain) maps input velocity into painted velocity at release;
// action thresholds and pointer tracking continue to use raw coordinates.
function dragResponse(distance, detent, resistance) {
    if (!Number.isFinite(distance)) return { offset: 0, gain: 0 };
    detent = bounded(detent, 88, 1, 4096);
    resistance = bounded(resistance, 0.4, 0, 2);
    var excess = Math.max(0, Math.abs(distance) - detent);
    if (excess === 0 || resistance === 0) return { offset: distance, gain: 1 };
    var divisor = 1 + resistance * excess / detent;
    return { offset: (distance < 0 ? -1 : 1) * (detent + excess / divisor),
        gain: 1 / (divisor * divisor) };
}

// Preserve unit gain through the detent, then compress the excess into
// the available headroom. Apply the same derivative to release velocity.
function pullResponse(style, distance, span, headroom) {
    var excess = Math.max(0, distance - span);
    if (excess === 0) return {offset: Math.max(0, distance), gain: distance < 0 ? 0 : 1};
    if (!style.spatial || style.resolved.overshoot <= 0 || style.resolved.gestureSpring <= 0
            || style.resolved.curveChoice === "smooth" || style.resolved.curveChoice === "snappy")
        return {offset: span, gain: 0};
    var drag = style.dragResponse(excess, headroom, 0);
    var divisor = 1 + drag.offset / headroom;
    return {offset: span + drag.offset / divisor, gain: drag.gain / (divisor * divisor)};
}

// Edge reveals can travel past rest. Keep alpha bounded while handing
// the painted geometry directly to MotionTransition's kinetic driver.
function followEdgePull(pose) {
    var p = pose.trackProgress;
    pose.restingClosed = false;
    pose.reveal = pose.anchorReveal + (1 - pose.anchorReveal) * p;
    pose.poseX = pose.anchorX * (1 - p);
    pose.poseY = pose.anchorY * (1 - p);
    pose.poseScale = 1 + (pose.anchorScale - 1) * (1 - p);
    pose.poseRotation = pose.anchorRotation * (1 - p);
    pose.fadeAmount = pose.style.fade ? pose.anchorFade + (1 - pose.anchorFade) * Math.min(1, p) : 1;
}

// Continue resistance in the same coordinate space after a re-grab. Invert
// the rubber band to recover the virtual raw position from its painted pose.
// An extreme spring overshoot can exceed its asymptote; keep that position
// exactly at t=0 and smoothly reduce the exceptional residual on return.
function anchoredDragResponse(distance, detent, resistance, anchor) {
    anchor = Number.isFinite(anchor) ? anchor : 0;
    if (!Number.isFinite(distance)) return { offset: anchor, gain: 0 };
    detent = bounded(detent, 88, 1, 4096);
    resistance = bounded(resistance, 0.4, 0, 2);
    if (resistance === 0 || Math.abs(anchor) <= detent)
        return dragResponse(anchor + distance, detent, resistance);
    var sign = anchor < 0 ? -1 : 1;
    var excess = Math.abs(anchor) - detent;
    var cap = detent / resistance;
    // For a pose at/beyond the asymptote, use a shifted local curve. It
    // remains finite even when spring overshoot cannot be inverted.
    if (excess >= cap * 0.98) {
        var painted = dragResponse(anchor + distance, detent, resistance);
        var atAnchor = dragResponse(anchor, detent, resistance);
        return { offset: anchor + painted.offset - atAnchor.offset, gain: painted.gain };
    }
    var raw = sign * (detent + excess / (1 - excess / cap));
    var response = dragResponse(raw + distance, detent, resistance);
    if (distance === 0) response.offset = anchor;
    return response;
}

// C1 soft stop. Within a shoulder of width 2*w the derivative
// decreases linearly from 1 to 0. No positions escape the paint bounds.
function boundaryShoulder(lower, upper, softness) {
    return Math.min(16, Math.max(0, (upper - lower) / 4)) * bounded(softness, 0, 0, 1);
}
function boundaryPose(value, lower, upper, w) {
    if (w <= 0) return {offset: bounded(value, lower, lower, upper), gain: value < lower || value > upper ? 0 : 1};
    if (value < lower + w) {
        var u = bounded((value - lower + w) / (2 * w), 0, 0, 1);
        return {offset: lower + w * u * u, gain: u};
    }
    if (value > upper - w) {
        var u = bounded((upper + w - value) / (2 * w), 0, 0, 1);
        return {offset: upper - w * u * u, gain: u};
    }
    return {offset: value, gain: 1};
}
function boundedDragResponse(distance, detent, resistance, anchor, lower, upper, softness) {
    lower = Number.isFinite(lower) ? lower : 0;
    upper = Number.isFinite(upper) ? Math.max(lower, upper) : lower;
    anchor = bounded(anchor, bounded(0, lower, lower, upper), lower, upper);
    var w = boundaryShoulder(lower, upper, softness), virtual = anchor;
    // Invert the shoulder for re-grab continuity, then invert the rubber band.
    if (w > 0 && anchor < lower + w) virtual = lower - w + 2 * Math.sqrt(w * (anchor - lower));
    else if (w > 0 && anchor > upper - w) virtual = upper + w - 2 * Math.sqrt(w * (upper - anchor));
    var raw = anchoredDragResponse(distance, detent, resistance, virtual);
    var pose = boundaryPose(raw.offset, lower, upper, w);
    return {offset: distance === 0 ? anchor : pose.offset, gain: raw.gain * pose.gain,
        raw: raw.offset, lower: lower, upper: upper, soft: w > 0};
}
function boundaryVelocity(response, velocity) {
    if (!response || !Number.isFinite(velocity)) return 0;
    // Hard edges permit inward motion at exact contact, but not if the
    // virtual pointer is still beyond the edge. Soft edges use their C1 gain.
    if (!response.soft && ((response.raw <= response.lower && velocity < 0)
            || (response.raw >= response.upper && velocity > 0))) return 0;
    return velocity * response.gain;
}

// Only known local shell actions can be selected. No commands or arguments
// are accepted from a recipe. Unknown values fall back to the old action.
// Map only fixed native KWin action IDs, never user-supplied commands.
// Match only the desktop entry's exact normalized task identity. Unknown
// aliases are deliberately not guessed. First-window launch observation
// is not a success report or proof of causation.
function launchAnchorId(entryId) {
    if(typeof entryId!=="string" || entryId.length>255) return "";
    var id=entryId.toLowerCase().replace(/\.desktop$/,"");
    return /^[a-z0-9][a-z0-9._-]*$/.test(id) ? id : "";
}
function launchAnchorDecision(pending,counts,now,available) {
    if(!pending || !launchAnchorId(pending.id) || !Number.isFinite(pending.until)
        || !Number.isFinite(now) || now>=pending.until || !available) return "cancel";
    var count=counts && Object.prototype.hasOwnProperty.call(counts,pending.id) ? counts[pending.id] : 0;
    return Number.isInteger(count)&&count>0 ? "observed" : "wait";
}
function workspaceShortcut(action) {
    return action==="workspacePrevious" ? "Switch to Previous Desktop"
        : action==="workspaceNext" ? "Switch to Next Desktop" : "";
}
function dockSwipeAction(resolved, direction) {
    if (direction !== -1 && direction !== 1) return "none";
    var choice = direction < 0 ? resolved.dockSwipeUpAction : resolved.dockSwipeDownAction;
    var allowed = ["windows", "controls", "workspacePrevious", "workspaceNext", "none"];
    if(direction>0) allowed.push("apps");
    return allowed.indexOf(choice) >= 0 ? choice : direction < 0 ? "apps" : "dismiss";
}

// Mix a spring with a C1 monotone cubic on equal segment times.
// Constrain every Bezier control point: convex hull containment guarantees
// the entire path without per-frame clamping or boundary velocity jumps.
// Constrain a precomputed finite spring using its Bezier control hull.
 // Blend towards a C1 monotone reference only as much as necessary.
 // All kinetic curves have linear X in each segment.
function limitKineticPlan(plan, lower, upper, strength) {
    var start=plan.from,end=plan.to,points=plan.curve,delta=end-start;
    if(!plan.duration||!points.length||!delta) return plan;
    var base=[],weight=bounded(strength,1,0,1),left=0;
    function smooth(t){return t*t*(3-2*t);}
    function tangent(t){return 6*t*(1-t);}
    for(var i=0;i<points.length;i+=6){
        var right=points[i+4],h=(right-left)/3;
        base.push(points[i],smooth(left)+h*tangent(left),points[i+2],
            smooth(right)-h*tangent(right),right,smooth(right));
        left=right;
    }
    for(var k=1;k<points.length;k+=2){
        var value=start+delta*base[k],shift=delta*(points[k]-base[k]);
        if(shift>0) weight=Math.min(weight,(upper-value)/shift);
        else if(shift<0) weight=Math.min(weight,(lower-value)/shift);
    }
    weight=bounded(weight,0,0,1);
    return Object.assign({},plan,{curve:points.map(function(value,i){
        return i%2===0?value:base[i]+(value-base[i])*weight;
    })});
}
function pinchReturnPlan(resolved, axis, from, milliseconds, lower, upper) {
    var start = bounded(from, 0, lower, upper);
    var ordinary = kineticPlan(resolved, start, 0, 0, milliseconds, "exit");
    var strength = bounded(resolved.pinchRebound, 0, 0, 1);
    if (!strength || !ordinary.duration) return ordinary;
    var recipe = axisRecipe(resolved, axis);
    var elastic = kineticPlan(recipe, start, 0, 0, milliseconds, "settle");
    var points = elastic.curve, segments = points.length / 6;
    var base = [], weight = strength;
    function smooth(t) { return t * t * (3 - 2 * t); }
    function tangent(t) { return 6 * t * (1 - t); }
    for (var i = 0; i < segments; i++) {
        var a = i / segments, z = (i + 1) / segments, h = (z - a) / 3;
        base.push(a + h, smooth(a) + h * tangent(a), z - h,
            smooth(z) - h * tangent(z), z, smooth(z));
    }
    for (var k = 1; k < points.length; k += 2) {
        var value = start * (1 - base[k]);
        var delta = -start * (points[k] - base[k]);
        if (delta > 0) weight = Math.min(weight, (upper - value) / delta);
        else if (delta < 0) weight = Math.min(weight, (lower - value) / delta);
    }
    weight = bounded(weight, 0, 0, 1);
    elastic.curve = points.map(function(value, i) {
        return i % 2 === 0 ? value : base[i] + (value - base[i]) * weight;
    });
    return elastic;
}

function kineticPlan(resolved, from, to, velocity, milliseconds, role) {
    var start = Number.isFinite(from) ? from : 0;
    var end = Number.isFinite(to) ? to : 0;
    var duration = end === start ? 0
            : Math.round(bounded(milliseconds, 0, 0, 1600));
    return { from: start, to: end, duration: duration,
        curve: gestureCurve(resolved, start, end, velocity, duration, role) };
}

// Finite normalized spring with hard-wall restitution. Only opt-in
// settlement uses this model; exit paths and normal gesture decisions remain
// unchanged. 96 Hermite segments are built once from 768 integration steps.
function boundedKineticPlan(resolved, from, to, velocity, milliseconds, role, lower, upper) {
    // Collision plans replace the ordinary curve completely. Only compute
    // the shared duration until the collision eligibility is known.
    var duration = from === to ? 0 : Math.round(bounded(milliseconds, 0, 0, 1600));
    var span = Number.isFinite(lower) && Number.isFinite(upper) ? upper - lower : NaN;
    var restitution = bounded(resolved.gestureCollision, 0, 0, 0.8);
    if (restitution <= 0 || role !== "settle" || duration === 0
            || resolved.gestureSpring <= 0 || resolved.curveChoice === "smooth" || resolved.curveChoice === "snappy"
            || !Number.isFinite(from) || !Number.isFinite(to)
            || !Number.isFinite(span) || span < 0.001
            || from < lower || from > upper || to < lower || to > upper)
        return kineticPlan(resolved, from, to, velocity, milliseconds, role);
    var lo = (lower - to) / span, hi = (upper - to) / span;
    var x = (from - to) / span;
    var v = bounded(velocity * resolved.gestureMomentum * duration / (1000 * span), 0, -6, 6);
    var omega = bounded(10 * resolved.springFrequency * Math.sqrt(resolved.gestureStiffness / resolved.gestureMass), 10, 2.5, 28);
    var zeta = resolved.gestureSpringModel === "mechanical" ? resolved.gestureDampingRatio : 0.25 + resolved.damping * 0.9;
    zeta = bounded(zeta / Math.sqrt(Math.max(0.25, resolved.gestureSpring)), 0.65, 0.1, 2);
    var extra = bounded(resolved.gestureNonlinearDamping, 0, 0, 1);
    var segments = 96, substeps = 8, dt = 1 / (segments * substeps);
    var samples = [from], collisions = 0;
    for (var i = 1; i <= segments * substeps; ++i) {
        // Semi-implicit Euler is stable at this bounded omega*dt. The
        // collision step reflects only the outward normal and removes energy.
        v = bounded(v + (-omega * omega * x - 2 * zeta * omega * v - extra * 1.5 * v * Math.abs(v)) * dt, 0, -12, 12);
        x += v * dt;
        if (x < lo) {
            x = Math.min(hi, lo + (lo - x) * restitution);
            if (v < 0) { v = -v * restitution; collisions++; }
        } else if (x > hi) {
            x = Math.max(lo, hi - (x - hi) * restitution);
            if (v > 0) { v = -v * restitution; collisions++; }
        }
        if (i % substeps === 0) {
            var t = i / (segments * substeps), u = Math.max(0, (t - 0.8) / 0.2);
            var tail = 1 - u*u*u*(10 + u*(-15 + 6*u));
            samples.push(i === segments * substeps ? to : bounded(to + x * span * tail, to, lower, upper));
        }
    }
    // Shape-preserving tangents prevent cubic interpolation from tunnelling
    // through a wall between samples. Impact is resolved at the fixed-step
    // scale; the display spline smooths the discontinuity within a segment.
    var secants = [], tangents = [0], points = [], delta = to - from;
    for (var i = 0; i < segments; ++i) secants[i] = samples[i + 1] - samples[i];
    tangents[0] = secants[0];
    for (var i = 1; i < segments; ++i) {
        var a = secants[i - 1], b = secants[i];
        tangents[i] = a * b > 0 ? 2 * a * b / (a + b) : 0;
    }
    tangents[segments] = 0;
    for (var i = 0; i < segments; ++i) {
        var p = (samples[i] - from) / delta, q = (samples[i + 1] - from) / delta;
        points.push((i + 1 / 3) / segments, p + tangents[i] / (3 * delta),
            (i + 2 / 3) / segments, q - tangents[i + 1] / (3 * delta),
            (i + 1) / segments, i === segments - 1 ? 1 : q);
    }
    return {from: from, to: to, duration: duration, curve: points, collisions: collisions};
}

function samplePlan(plan, milliseconds) {
    if (plan.duration === 0 || milliseconds >= plan.duration) return plan.to;
    var progress = sampleKinetic(plan.curve, Math.max(0, milliseconds) / plan.duration);
    return plan.from + (plan.to - plan.from) * progress;
}

// Exact derivative of the precomputed cubic, in value units per second.
// Used by the preview diagnostics; production animation still samples only
// the position and never runs a numerical integration loop.
function samplePlanVelocity(plan, milliseconds) {
    if (!plan || plan.duration === 0 || milliseconds >= plan.duration) return 0;
    var points = plan.curve, segments = points.length / 6;
    var position = Math.max(0, milliseconds) / plan.duration * segments;
    var segment = Math.min(segments - 1, Math.floor(position));
    var t = position - segment, u = 1 - t, i = segment * 6;
    var a = segment === 0 ? 0 : points[i - 1];
    var b = points[i + 1], c = points[i + 3], d = points[i + 5];
    var derivative = 3 * (u * u * (b - a) + 2 * u * t * (c - b) + t * t * (d - c)) * segments;
    return derivative * (plan.to - plan.from) * 1000 / plan.duration;
}

// One-sided, analytic acceleration of the piecewise cubic, in units/s².
// At a join use the next segment; at completion the stationary pose is zero.
function samplePlanAcceleration(plan, milliseconds) {
    if (!plan || plan.duration === 0 || milliseconds >= plan.duration) return 0;
    var points = plan.curve, segments = points.length / 6;
    var position = Math.max(0, milliseconds) / plan.duration * segments;
    var segment = Math.min(segments - 1, Math.floor(position));
    var t = position - segment, i = segment * 6;
    var a = segment === 0 ? 0 : points[i - 1];
    var b = points[i + 1], c = points[i + 3], d = points[i + 5];
    var second = 6 * ((1 - t) * (c - 2 * b + a) + t * (d - 2 * c + b));
    var rate = segments * 1000 / plan.duration;
    return second * (plan.to - plan.from) * rate * rate;
}

// Stable roots of a quadratic on a unit segment. A near-linear derivative
// is handled without dividing by a tiny leading coefficient.
function unitRoots(a, b, c) {
    var epsilon = 1e-10;
    if (Math.abs(a) < epsilon) return Math.abs(b) < epsilon ? [] : [-c / b];
    var discriminant = b * b - 4 * a * c;
    if (discriminant < -epsilon) return [];
    var root = Math.sqrt(Math.max(0, discriminant));
    var q = -0.5 * (b + (b >= 0 ? root : -root));
    return Math.abs(q) < epsilon ? [-b / (2 * a)] : [q / a, c / q];
}

// A graph uses 97 uniformly spaced samples, but its reported position and
// velocity extrema are evaluated at the analytic cubic/derivative roots.
// No device frame-rate claim: these are the extrema of the planned curve.
function planTrace(plan) {
    if (!plan) return null;
    var values = [], velocities = [], accelerations = [];
    var minAcceleration = 0, maxAcceleration = 0, maxAccelerationJump = 0;
    var previousEndAcceleration = null;
    var min = Math.min(plan.from, plan.to), max = Math.max(plan.from, plan.to);
    var minVelocity = 0, maxVelocity = 0, peakTime = 0, peak = 0, overshootTime = plan.duration;
    var direction = plan.to >= plan.from ? 1 : -1, overshoot = 0;
    for (var i = 0; i <= 96; ++i) {
        var time = i / 96 * plan.duration;
        values.push(samplePlan(plan, time));
        velocities.push(samplePlanVelocity(plan, time));
        accelerations.push(samplePlanAcceleration(plan, time));
    }
    if (plan.duration > 0) {
        var points = plan.curve, segments = points.length / 6, delta = plan.to - plan.from;
        for (var segment = 0; segment < segments; ++segment) {
            var k = segment * 6;
            var a = segment === 0 ? 0 : points[k - 1];
            var b = points[k + 1], c = points[k + 3], d = points[k + 5];
            // Power basis P(t) = a + B*t + C*t² + D*t³.
            var B = 3 * (b - a), C = 3 * (c - 2 * b + a), D = d - 3 * c + 3 * b - a;
            var rate = segments * 1000 / plan.duration;
            var initialAcceleration = 2 * C * delta * rate * rate;
            var endAcceleration = (2 * C + 6 * D) * delta * rate * rate;
            minAcceleration = Math.min(minAcceleration, initialAcceleration, endAcceleration);
            maxAcceleration = Math.max(maxAcceleration, initialAcceleration, endAcceleration);
            if (previousEndAcceleration !== null)
                maxAccelerationJump = Math.max(maxAccelerationJump, Math.abs(initialAcceleration - previousEndAcceleration));
            previousEndAcceleration = endAcceleration;
            if (segment === segments - 1)
                maxAccelerationJump = Math.max(maxAccelerationJump, Math.abs(endAcceleration));
            var roots = [0, 1].concat(unitRoots(3 * D, 2 * C, B));
            for (var j = 0; j < roots.length; ++j) {
                var t = roots[j];
                if (!(t >= 0 && t <= 1)) continue;
                var value = plan.from + delta * (a + t * (B + t * (C + t * D)));
                min = Math.min(min, value);
                max = Math.max(max, value);
                var beyond = direction * (value - plan.to);
                if (beyond > overshoot + 1e-9) {
                    overshoot = beyond;
                    overshootTime = (segment + t) / segments * plan.duration;
                }
            }
            // Speed extrema occur at both endpoints or where P'' is zero.
            var candidates = [0, 1];
            if (Math.abs(D) > 1e-10) candidates.push(-C / (3 * D));
            for (var j = 0; j < candidates.length; ++j) {
                var t = candidates[j];
                if (!(t >= 0 && t <= 1)) continue;
                var v = (B + t * (2 * C + 3 * D * t)) * segments * delta * 1000 / plan.duration;
                minVelocity = Math.min(minVelocity, v);
                maxVelocity = Math.max(maxVelocity, v);
                if (Math.abs(v) > peak) {
                    peak = Math.abs(v);
                    peakTime = (segment + t) / segments * plan.duration;
                }
            }
        }
    }
    return { values: values, velocities: velocities, accelerations: accelerations,
        minAcceleration: minAcceleration, maxAcceleration: maxAcceleration, maxAccelerationJump: maxAccelerationJump,
        min: min, max: max, target: plan.to,
        minVelocity: minVelocity, maxVelocity: maxVelocity, peakTime: peakTime, overshootTime: overshootTime,
        duration: plan.duration, peakSpeed: peak, overshoot: overshoot,
        initialVelocity: samplePlanVelocity(plan, 0) };
}

// Control points may never run backwards in time. Keeping the x controls
// ordered is stricter than the mathematical monotonicity requirement and
// avoids degenerate Qt BezierSpline inversion on older renderers.
function customBezier(settings) {
    var x1 = value(settings, "curveX1"), x2 = value(settings, "curveX2");
    return [Math.min(x1, x2), value(settings, "curveY1"), Math.max(x1, x2), value(settings, "curveY2"), 1, 1];
}

/* BezierEasing v2.1.0 — adapted polynomial and Newton inversion in splineSlope.
 * Source: https://github.com/gre/bezier-easing/blob/b9f7a8b623c00ecdbf304c2d542adfa9e5c63872/src/index.js
 * Changes: segment normalization, bounded iteration, verified dyadic cell
 * and original subdivision fallback; no sample table or module dependency.
 *
 * Copyright (c) 2014 Gaëtan Renaudeau
 *
 * Permission is hereby granted, free of charge, to any person
 * obtaining a copy of this software and associated documentation
 * files (the "Software"), to deal in the Software without
 * restriction, including without limitation the rights to use,
 * copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the
 * Software is furnished to do so, subject to the following
 * conditions:
 *
 * The above copyright notice and this permission notice shall be
 * included in all copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
 * EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES
 * OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
 * NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT
 * HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
 * WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
 * FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR
 * OTHER DEALINGS IN THE SOFTWARE.
 */
// Time-domain dy/dx of a Qt BezierSpline, including nonuniform X handles.
// Used only when retargeting an ordinary transition, never per input/frame.
// Invert cubic X with verified Newton acceleration or bisection; cap tangents so
// legal custom curves with flat X handles cannot inject infinite energy.
function splineSlope(points, phase) {
    if (!Array.isArray(points) || !points.length || points.length % 6 !== 0
            || !Number.isFinite(phase) || phase >= 1) return 0;
    var x = Math.max(0, phase);
    var i = 0;
    while (i + 6 < points.length && x >= points[i + 4]) i += 6;
    var ax = i === 0 ? 0 : points[i - 2], ay = i === 0 ? 0 : points[i - 1];
    var bx = points[i], by = points[i + 1], cx = points[i + 2], cy = points[i + 3];
    var dx = points[i + 4], dy = points[i + 5];
    if (![ax, ay, bx, by, cx, cy, dx, dy].every(Number.isFinite) || dx <= ax) return 0;
    function at(t, a, b, c, d) {
        var u = 1 - t;
        return u*u*u*a + 3*u*u*t*b + 3*u*t*t*c + t*t*t*d;
    }
    function derivative(t, a, b, c, d) {
        var u = 1 - t;
        return 3 * (u*u*(b-a) + 2*u*t*(c-b) + t*t*(d-c));
    }
    var lo = 0, hi = 1;
    // BezierEasing v2.1.0 (MIT, Gaëtan Renaudeau): Horner cubic and
    // Newton-Raphson inversion. Unlike a CSS easing value, we need dy/dx,
    // so an approximate X residual alone is not sufficient near flat X.
    // Restrict acceleration to well-conditioned monotone segments. Verify
    // the *same* dyadic cell as the original 32 bisections using Bernstein
    // evaluation; otherwise use the unchanged bounded subdivision.
    var span = dx - ax, solved = false;
    if (ax >= 0 && dx <= 1 && span >= 0.01 && x >= ax && x <= dx
            && Math.min(bx - ax, cx - bx, dx - cx) >= span * 0.05) {
        var x1 = (bx - ax) / span, x2 = (cx - ax) / span;
        var a = 1 - 3 * x2 + 3 * x1, b = 3 * x2 - 6 * x1, c = 3 * x1;
        var target = (x - ax) / span, guess = target;
        for (var n = 0; n < 6; n++) {
            var slope = (3 * a * guess + 2 * b) * guess + c;
            var next = guess - ((((a * guess + b) * guess + c) * guess) - target) / slope;
            if (!(next >= 0 && next <= 1) || next === guess) break;
            guess = next;
        }
        var grid = 4294967296; // 2^32, exactly representable as a double
        var cell = Math.max(0, Math.min(grid - 1, Math.ceil(guess * grid) - 1));
        var lower = cell / grid, upper = (cell + 1) / grid;
        // Strict < matches the original tie rule (equal X selects hi).
        if ((cell === 0 || at(lower, ax, bx, cx, dx) < x)
                && (cell === grid - 1 || at(upper, ax, bx, cx, dx) >= x)) {
            lo = lower;
            hi = upper;
            solved = true;
        }
    }
    if (!solved) {
        for (var j = 0; j < 32; j++) {
            var mid = (lo + hi) / 2;
            if (at(mid, ax, bx, cx, dx) < x) lo = mid;
            else hi = mid;
        }
    }
    var t = Math.max(0.000001, Math.min(0.999999, (lo + hi) / 2));
    var vx = derivative(t, ax, bx, cx, dx), vy = derivative(t, ay, by, cy, dy);
    return bounded(vy / Math.max(1e-12, vx), 0, -32, 32);
}

function bezierPoint(points, phase) {
    var t = bounded(phase, 0, 0, 1), u = 1 - t;
    return {x: 3 * u * u * t * points[0] + 3 * u * t * t * points[2] + t * t * t,
        y: 3 * u * u * t * points[1] + 3 * u * t * t * points[3] + t * t * t};
}

function keyframeHandles(settings) {
    return [value(settings, "keyframeTime1"), value(settings, "keyframeValue1"),
        value(settings, "keyframeTime2"), value(settings, "keyframeValue2")];
}

// Shape-preserving Hermite interpolation. Harmonic interior tangents
// prevent additional overshoot between keys; sign reversals have zero slope.
// Convert each nonuniform time interval into Qt's native cubic spline.
function keyframeCurve(handles) {
    return shapePreservingCurve([bounded(handles[0], 0.25, 0.1, 0.45),
        bounded(handles[1], 0.45, -0.3, 1.3), bounded(handles[2], 0.7, 0.55, 0.9),
        bounded(handles[3], 1.05, -0.3, 1.3)]);
}
function canonicalTimeline(handles) {
    if (!Array.isArray(handles) || handles.length < 2 || handles.length > 12 || handles.length % 2 !== 0)
        return [0.22,0.28,0.48,0.75,0.76,1.04];
    var count = handles.length / 2, last = 0, out = [];
    for (var i = 0; i < count; i++) {
        var time = Math.round(bounded(handles[2*i], (i+1)/(count+1), 0.04, 0.96)*100);
        time = Math.max(last+4, Math.min(100-4*(count-i),time));
        out.push(time/100, bounded(handles[2*i+1], time/100, -0.3, 1.3));
        last = time;
    }
    return out;
}
function timelineHandles(settings) {
    var count = value(settings, "timelineCount"), points = [];
    for (var i = 1; i <= count; i++)
        points.push(value(settings, "timelineTime"+i), value(settings, "timelineValue"+i));
    return canonicalTimeline(points);
}
// Generalize the same PCHIP/Hermite model without changing the old two-key
// representation. Endpoints are fixed and all segment X coordinates linear.
function shapePreservingCurve(handles) {
    var t = [0], y = [0], d = [], h = [], m = [], out = [];
    for (var i = 0; i < handles.length; i += 2) {
        t.push(handles[i]); y.push(handles[i+1]);
    }
    t.push(1); y.push(1);
    var count = t.length - 1;
    for (var i = 0; i <= count; i++) m.push(0);
    for (var i = 0; i < count; ++i) {
        h[i] = t[i + 1] - t[i];
        d[i] = (y[i + 1] - y[i]) / h[i];
    }
    for (var i = 1; i < count; ++i) {
        if (d[i - 1] * d[i] > 0) {
            var w1 = 2 * h[i] + h[i - 1], w2 = h[i] + 2 * h[i - 1];
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i]);
        }
    }
    for (var i = 0; i < count; ++i) {
        var third = h[i] / 3;
        out.push(t[i] + third, y[i] + third * m[i], t[i + 1] - third,
            y[i + 1] - third * m[i + 1], t[i + 1], y[i + 1]);
    }
    return out;
}
function timelineAxisKey(axis) {
    return axis === "x" ? "X" : axis === "y" ? "Y" : axis === "scale" ? "Scale"
        : axis === "rotation" ? "Rotation" : axis === "opacity" ? "Opacity" : "";
}
function timelineDetached(settings,axis) {
    var key=timelineAxisKey(axis);
    return !!key && value(settings,"timeline"+key+"Mode")==="independent"
        && value(settings,"timeline"+key+"Timing")==="independent";
}
function timelineTrackHandles(settings, axis) {
    var points = timelineHandles(settings), key = timelineAxisKey(axis);
    if (!key) return points;
    var independent = value(settings,"timeline"+key+"Mode")==="independent", previous=0;
    if (!independent && axis!=="opacity") return points;
    if(timelineDetached(settings,axis)) {
        points=[];
        for(var i=1;i<=value(settings,"timeline"+key+"Count");i++)
            points.push(value(settings,"timeline"+key+"Time"+i),value(settings,"timeline"+key+"Value"+i));
        points=canonicalTimeline(points);
    }
    for (var i=0;i<points.length/2;i++) {
        var y=independent ? value(settings,"timeline"+key+"Value"+(i+1)) : 1-Math.pow(1-points[2*i],3);
        if(axis==="opacity") { y=bounded(y,previous,previous,1); previous=y; }
        points[2*i+1]=y;
    }
    return points;
}
// Shared-time tracks keep their previous semantics. Detached tracks own
// their key times and count and are never shifted by the master editor.
function timelineSample(curve,time) {
    var x=bounded(time,0,0,1),i=0;
    while(i+6<curve.length && x>curve[i+4]) i+=6;
    var left=i?curve[i-2]:0,right=curve[i+4],a=i?curve[i-1]:0;
    var t=bounded((x-left)/(right-left),0,0,1),u=1-t;
    return u*u*u*a+3*u*u*t*curve[i+1]+3*u*t*t*curve[i+3]+t*t*t*curve[i+5];
}
function timelineRetiming(settings,axis,detach) {
    var key=timelineAxisKey(axis);
    if(!key || value(settings,"timeline"+key+"Mode")!=="independent") return null;
    var prefix="timeline"+key,overrides=Object.assign({},settings.motionOverrides||{});
    var points=timelineTrackHandles(settings,axis);
    if(detach===timelineDetached(settings,axis)) return normalizeOverrides(overrides);
    if(detach) {
        overrides[prefix+"Timing"]="independent";
        overrides[prefix+"Count"]=points.length/2;
        for(var i=0;i<points.length/2;i++){
            overrides[prefix+"Time"+(i+1)]=points[2*i];
            overrides[prefix+"Value"+(i+1)]=points[2*i+1];
        }
    } else {
        var curve=timelineCurve(points),master=timelineHandles(settings);
        delete overrides[prefix+"Timing"];
        for(var i=0;i<master.length/2;i++) overrides[prefix+"Value"+(i+1)]=timelineSample(curve,master[2*i]);
    }
    return normalizeOverrides(overrides);
}
// A single normalized override map is persisted by Config.
function timelineEdit(settings, points, axis, operation, index) {
    var old = timelineHandles(settings), next = canonicalTimeline(points);
    var overrides = Object.assign({}, settings && settings.motionOverrides || {});
    var key = timelineAxisKey(axis);
    if (key) {
        var detached=timelineDetached(settings,axis);
        if (!detached && next.length !== old.length) return null;
        overrides["timeline"+key+"Mode"] = "independent";
        if(detached) {
            overrides["timeline"+key+"Count"]=next.length/2;
            for(var i=0;i<next.length/2;i++) overrides["timeline"+key+"Time"+(i+1)]=next[2*i];
        }
        var previous=0;
        for(var i=0;i<next.length/2;i++) {
            var y=next[i*2+1];
            if(axis==="opacity") { y=bounded(y,previous,previous,1); previous=y; }
            overrides["timeline"+key+"Value"+(i+1)]=y;
        }
        return normalizeOverrides(overrides);
    }
    var count = next.length/2;
    if (operation === "insert" || operation === "remove") {
        var oldCount = old.length/2;
        if (!Number.isInteger(index) || index<0 || index>=(operation==="insert"?count:oldCount)
            || count!==oldCount+(operation==="insert"?1:-1)) return null;
        timelineAxes.forEach(function(a) {
            var k = timelineAxisKey(a);
            if (value(settings,"timeline"+k+"Mode")!=="independent" || timelineDetached(settings,a)) return;
            var p = timelineTrackHandles(settings,a), values = [];
            for(var j=0;j<p.length/2;j++) values.push(p[j*2+1]);
            if(operation==="insert") {
                var curve=timelineCurve(p), segment=index*6, left=index===0?0:p[(index-1)*2];
                var right=index===oldCount?1:p[index*2];
                var t=bounded((next[index*2]-left)/(right-left),0.5,0,1), u=1-t;
                var y0=index===0?0:curve[segment-1];
                var y=u*u*u*y0+3*u*u*t*curve[segment+1]+3*u*t*t*curve[segment+3]+t*t*t*curve[segment+5];
                values.splice(index,0,y);
            } else values.splice(index,1);
            for(var j=0;j<values.length;j++) overrides["timeline"+k+"Value"+(j+1)]=values[j];
        });
    }
    overrides.timelineCount=count;
    for(var i=0;i<count;i++) {
        overrides["timelineTime"+(i+1)]=next[2*i];
        overrides["timelineValue"+(i+1)]=next[2*i+1];
    }
    return normalizeOverrides(overrides);
}
function timelineTransitionTracks(settings, channel, spatial) {
    if (!spatial || (channel!=="dock" && channel!=="sheet") || value(settings,"curve")!=="timeline") return {};
    var result={};
    timelineAxes.forEach(function(axis) {
        if(value(settings,"timeline"+timelineAxisKey(axis)+"Mode")==="independent")
            result[axis]=timelineCurve(timelineTrackHandles(settings,axis));
    });
    return result;
}
// Precision edits preserve every other handle and the common-time policy.
function nudgeTimelineKey(handles,index,axis,ownsTimes,dt,dv) {
    if(!Array.isArray(handles)||handles.length<2||handles.length>12||handles.length%2
        ||!handles.every(Number.isFinite)||!Number.isInteger(index)||index<0||index%2||index+1>=handles.length
        ||!Number.isFinite(dt)||!Number.isFinite(dv)) return null;
    var next=handles.slice();
    if(ownsTimes && dt!==0) next[index]=bounded(
        Math.round((next[index]+bounded(dt,0,-0.05,0.05))*100)/100,next[index],
        index>0?next[index-2]+0.04:0.04,index+2<next.length?next[index+2]-0.04:0.96);
    if(dv!==0) next[index+1]=bounded(
        Math.round((next[index+1]+bounded(dv,0,-0.05,0.05))*1000000000000)/1000000000000,next[index+1],
        axis==="opacity"?(index>0?next[index-1]:0):-0.3,
        axis==="opacity"?(index+2<next.length?next[index+3]:1):1.3);
    return next;
}
function timelineCurve(handles) {
    return shapePreservingCurve(canonicalTimeline(handles));
}
// Insert at the widest interval, sampling the current spline at its midpoint.
// Return the new flattened handles and selected index; nothing is persisted here.
function addTimelineKey(handles) {
    var points = canonicalTimeline(handles);
    if (points.length >= 12) return {points: points, index: -1};
    var curve = timelineCurve(points), left = 0, widest = -1, best = 0, midpoint = 0;
    for (var i = 0; i <= points.length/2; i++) {
        var right = i*2 < points.length ? points[2*i] : 1;
        if (right-left > widest) { widest = right-left; best = i; midpoint = (left+right)/2; }
        left = right;
    }
    var k = best*6, a = best === 0 ? 0 : curve[k-1];
    var b = curve[k+1], c = curve[k+3], d = curve[k+5];
    var valueAtMid = (a+3*b+3*c+d)/8;
    points.splice(best*2,0,midpoint,valueAtMid);
    return {points: canonicalTimeline(points), index: best*2};
}

function localContactRecipe(settings) {
    return {
        sheetPairSensitivity:value(settings,"sheetPairSensitivity"),
        sheetThreeSensitivity:value(settings,"sheetThreeSensitivity"),
        sheetCornerSensitivity:value(settings,"sheetCornerSensitivity"),
        sheetPinchInAction:value(settings,"sheetPinchInAction"),
        sheetPinchOutAction:value(settings,"sheetPinchOutAction"),
        sheetThreeLeftAction:value(settings,"sheetThreeLeftAction"),
        sheetThreeRightAction:value(settings,"sheetThreeRightAction"),
        sheetCornerAction:value(settings,"sheetCornerAction")
    };
}
// Shared paint-only button deformation. The shell supplies hover and
// pointer pull; native controls can use pressure alone without changing hits.
function pressResponsePose(mode, stretch, pressure, hover) {
    stretch = bounded(stretch, 0, 0, 0.16);
    pressure = bounded(pressure, 0, -2, 3);
    var p = bounded(pressure, 0, 0, 1), h = bounded(hover, 0, 0, 1);
    var amount = Math.min(1.5, stretch / 0.035);
    if (mode === "lift" || mode === "tilt") {
        var size = mode === "lift" ? 1 + amount * (0.012*h - 0.014*p) : 1;
        return {scaleX: size, scaleY: size,
            rotation: mode === "tilt" ? amount * (0.7*h - 1.5*p) : 0,
            lift: mode === "lift" ? -amount * (2*h + 0.9*p) : 0};
    }
    // Aerated sugar foam: compression loses a little projected area, then
    // restores it on release. The signed recipe phase must survive zero:
    // rebound stretches vertically while the waist contracts. No new clock,
    // hit geometry, texture or independent overshoot on the effects track.
    var squash = mode === "squish";
    var compression = bounded(squash ? amount * 0.065 * bounded(pressure, 0, -1, 1)
        : stretch * pressure, 0, -0.16, 0.16);
    // Hover is a small isotropic swell; it yields continuously to contact.
    var swell = squash ? amount * 0.006 * h * (1 - p) : 0;
    var y = bounded(1 - compression + swell, 1, 0.84, 1.16);
    // A stylized area proxy (not a measured material modulus). At maximum
    // compression the face loses at most 3.84% before the user's scale cap.
    var area = (1 + swell) * (1 + swell) - 0.24 * Math.max(0, compression);
    var x = bounded(area / y, 1, 0.84, 1.16);
    return {scaleX: x, scaleY: y, rotation: 0, lift: 0};
}

function resolve(settings, channel) {
    // QML var properties may cross the engine boundary on every read.
    // Capture the current settings for this synchronous resolution only.
    var input = settings || {};
    var motionDistance = input.motionDistance;
    var animationsEnabled = input.animationsEnabled;
    settings = {
        motionBase: input.motionBase, motionDessert: input.motionDessert,
        animationsEnabled: animationsEnabled,
        motionEnabled: animationsEnabled === false ? undefined : input.motionEnabled,
        reducedMotion: input.reducedMotion,
        speed: input.speed, motionStrength: input.motionStrength,
        motionDistance: motionDistance === undefined ? input.travel : motionDistance,
        motionOverrides: input.motionOverrides
    };
    channel = normalizeChannel(channel);
    var baseId = known(bases, settings.motionBase, "house");
    var dessertId = known(desserts, settings.motionDessert, "marshmallow");
    var base = baseRecipes[baseId];
    var dessert = dessertRecipes[dessertId];
    var enabled = settings.animationsEnabled !== false && settings.motionEnabled !== false;
    var reduced = settings.reducedMotion === true;
    var economy = value(settings, "motionQuality") === "economy";
    var strength = value(settings, "motionStrength");
    var distance = value(settings, "motionDistance");
    // Zero distance/strength requests an immediate transition. Only reduced motion permits a geometry-free fade.
    var spatial = enabled && !reduced && strength > 0 && distance > 0;
    var travel = spatial ? Math.min(64, distance * strength * base.travel * dessert.travel) : 0;
    var stretch = spatial ? Math.min(0.16, 0.035 * strength * value(settings, "stretch") * base.scale * dessert.scale) : 0;
    var damping = value(settings, "damping");
    var elasticity = value(settings, "elasticity");
    var overshoot = spatial ? Math.min(3, base.bounce * dessert.bounce * elasticity * strength * (1 - 0.8 * damping)) : 0;
    var opacity = value(settings, "opacity");
    var fade = enabled && (spatial || reduced) && input.fades !== false && opacity > 0;
    var entryStyle = value(settings, "entryStyle");
    var exitStyle = value(settings, "exitStyle");
    if (entryStyle === "auto") entryStyle = channel === "notifications" && dessertId === "marshmallow" ? "slide" : dessert.entry;
    if (exitStyle === "auto") exitStyle = dessert.exit;
    var factor = value(settings, channel + "Factor");
    var durations = {};
    roles.forEach(function(role, index) {
        var settling = role === "release" || role === "settle";
        var length = base.times[index] * dessert.time * factor;
        if (settling) length *= dessert.release * (1 + (1 - damping) * elasticity * 0.22);
        durations[role] = length;
    });
    var curves = {};
    var choice = value(settings, "curve");
    // The three physical geometry roles share a curve for this resolved
    // recipe. Compute its trigonometric segments once, not once per role.
    var physicalPoints = choice === "physics" && spatial
        ? kineticCurve(0, overshoot, damping, value(settings, "springFrequency")) : null;
    var authoredPoints = null;
    if (spatial) {
        if (choice === "custom") authoredPoints = customBezier(settings);
        else if (choice === "keyframes") authoredPoints = keyframeCurve(keyframeHandles(settings));
        else if (choice === "timeline") authoredPoints = timelineCurve(timelineHandles(settings));
    }
    roles.forEach(function(role) {
        // All curves use BezierSpline. Qt's bezierCurve setter changes the
        // easing type itself, so mixing OutBack with a bezierCurve binding would
        // silently erase the requested spring. Linear x controls make these
        // cubic and back polynomials exact; snappy/sine are bounded approximations.
        if (role === "ambient") curves[role] = { type: "sine", points: [0.37, 0, 0.63, 1, 1, 1] };
        else if (role === "fade" || !spatial) curves[role] = { type: "cubic", points: [1 / 3, 1, 2 / 3, 1, 1, 1] };
        else if (choice === "smooth") curves[role] = { type: "cubic", points: [1 / 3, 1, 2 / 3, 1, 1, 1] };
        else if (choice === "snappy") curves[role] = { type: "quint", points: [0.16, 1, 0.3, 1, 1, 1] };
        else if (authoredPoints && role !== "press" && role !== "exit")
            curves[role] = {type: choice, points: authoredPoints.slice()};
        else if (physicalPoints && role !== "press" && role !== "exit") curves[role] = { type: "physics", points: physicalPoints };
        else if (choice === "spring" && role !== "press" && role !== "exit") curves[role] = { type: "back", points: [1 / 3, 1 + overshoot / 3, 2 / 3, 1, 1, 1] };
        else if (role === "press") curves[role] = { type: "bezier", points: [0.2, 0, 0.4, 1, 1, 1] };
        else if (role === "exit") curves[role] = { type: "bezier", points: [0.4, 0, 0.8, 1, 1, 1] };
        else curves[role] = { type: "bezier", points: [base.curve[0], base.curve[1], base.curve[2], base.curve[3] + Math.min(0.85, overshoot * 0.55), 1, 1] };
    });
    // Preserve legacy recipe IDs in saved settings, but never resolve "fade"
    // to a dry-fade in ordinary motion. Zoom/shrink retain a short path, too.
    var entryTravel = !spatial ? 0 : entryStyle === "fade" || entryStyle === "zoom" ? Math.min(6, travel) : travel;
    var exitTravel = !spatial ? 0 : exitStyle === "fade" || exitStyle === "shrink" ? Math.min(6, travel) : travel;
    return {
        base: baseId, dessert: dessertId, channel: channel,
        enabled: enabled, reduced: reduced, spatial: spatial,
        ambient: spatial && !economy && value(settings, "ambientEnabled"), fade: fade,
        economy: economy,
        speed: value(settings, "speed"), travel: travel, stretch: stretch,
        pressDepth: spatial ? Math.min(6, travel / 8 * value(settings, "pressDepth") * base.press * dessert.press) : 0,
        follow: spatial ? Math.min(6, travel / 3 * value(settings, "follow") * base.follow * dessert.follow) : 0,
        pressedScale: 1 - stretch,
        entryStyle: entryStyle, exitStyle: exitStyle,
        entryScale: spatial ? 1 - Math.max(0.02, Math.min(0.24, stretch * (entryStyle === "fade" ? 0 : entryStyle === "zoom" ? 2.2 : 0.65))) : 1,
        exitScale: spatial ? 1 - Math.max(0.02, Math.min(0.24, stretch * (exitStyle === "fade" ? 0 : exitStyle === "shrink" ? 2 : 0.4))) : 1,
        entryX: entryStyle === "slide" ? entryTravel * 1.6 : 0,
        entryY: entryStyle !== "slide" ? entryTravel : 0,
        exitX: exitStyle === "slide" ? exitTravel * 1.6 : 0,
        exitY: exitStyle !== "slide" ? exitTravel : 0,
        entryOpacity: fade ? 1 - opacity : 1, exitOpacity: fade ? 1 - opacity : 1,
        overshoot: overshoot, damping: damping, curveChoice: choice,
        pressRipple: !economy && channel === "controls" ? value(settings, "pressRipple") : 0,
        gestureElevation: !economy && ["dock", "sheet"].includes(channel) ? value(settings, "gestureElevation") : 0,
        liquidBridge: economy ? 0 : value(settings, "liquidBridge"),
        motionBlur: spatial && !economy ? value(settings, "motionBlur") : 0,
        surfaceMotionBlur: spatial && !economy && ["dock","sheet"].includes(channel) ? value(settings,"surfaceMotionBlur") : 0,
        glassRefraction: spatial && !economy ? value(settings, "glassRefraction") : 0,
        surfaceGlass: spatial && !economy && ["dock","sheet"].includes(channel) ? value(settings,"surfaceGlass") : 0,
        gestureParallax: !economy && ["sheet", "notifications", "launcher", "dock"].includes(channel) ? value(settings, "gestureParallax") : 0,
        sheetSharedElement: channel === "sheet" ? value(settings, "sheetSharedElement") : 0,
        sheetBackPreview: channel === "sheet" ? value(settings, "sheetBackPreview") : 0,
        gestureSpringModel: value(settings, "gestureSpringModel"),
        gestureMass: value(settings, "gestureMass"),
        gestureStiffness: value(settings, "gestureStiffness"),
        gestureDampingRatio: value(settings, "gestureDampingRatio"),
        gestureNonlinearDamping: value(settings, "gestureNonlinearDamping"),
        gestureRotationSpring: value(settings, "gestureRotationSpring"),
        pinchRebound: value(settings, "pinchRebound"),
        sheetPairSensitivity: channel==="sheet" ? value(settings,"sheetPairSensitivity") : 1,
        sheetThreeSensitivity: channel==="sheet" ? value(settings,"sheetThreeSensitivity") : 1,
        sheetCornerSensitivity: channel==="sheet" ? value(settings,"sheetCornerSensitivity") : 1,
        sheetCornerAction: channel==="sheet" ? value(settings,"sheetCornerAction") : "auto",
        sheetContactMode: channel==="sheet" ? value(settings,"sheetContactMode") : "auto",
        sheetThreeLeftAction: channel==="sheet" ? value(settings,"sheetThreeLeftAction") : "auto",
        sheetThreeRightAction: channel==="sheet" ? value(settings,"sheetThreeRightAction") : "auto",
        sheetPinchInAction: channel === "sheet" ? value(settings, "sheetPinchInAction") : "auto",
        sheetPinchOutAction: channel === "sheet" ? value(settings, "sheetPinchOutAction") : "auto",
        dockWindowAnchor: spatial && channel === "dock" && value(settings, "dockWindowAnchor") === "on",
        dockSwipeUpAction: channel === "dock" ? value(settings, "dockSwipeUpAction") : "auto",
        dockSwipeDownAction: channel === "dock" ? value(settings, "dockSwipeDownAction") : "auto",
        gestureHorizontalSpring: ["dock", "sheet", "ambient"].includes(channel) ? value(settings, "gestureHorizontalSpring") : 1,
        gestureVerticalSpring: ["dock", "sheet", "ambient"].includes(channel) ? value(settings, "gestureVerticalSpring") : 1,
        gestureScaleSpring: ["dock", "sheet"].includes(channel) ? value(settings, "gestureScaleSpring") : 1,
        gestureDeformation: value(settings, "gestureDeformation"),
        gestureVelocityDeformation: economy ? 0 : value(settings, "gestureVelocityDeformation"),
        widgetReflow: !economy && channel === "ambient" ? value(settings, "widgetReflow") : 0,
        notificationExpandReveal: !economy && channel === "notifications" ? value(settings, "notificationExpandReveal") : 0,
        transitionMomentum: ["dock", "sheet"].includes(channel) ? value(settings, "transitionMomentum") : 0,
        islandMorphMomentum: channel === "ambient" ? value(settings, "islandMorphMomentum") : 0,
        islandContentBlend: !economy && channel === "ambient" ? value(settings, "islandContentBlend") : 0,
        gestureMomentum: value(settings, "gestureMomentum"),
        // Only this channel's overrides enter its signature. Editing the
        // notification spring must not interrupt a dock or button animation.
        gestureSpring: value(settings, "gestureSpring") * (value(settings, channel + "GestureSpring") ?? 1),
        gestureCollision: ["dock", "sheet", "launcher"].includes(channel) ? value(settings, "gestureCollision") : 0,
        gestureBoundarySoftness: ["dock", "sheet", "launcher"].includes(channel) ? value(settings, "gestureBoundarySoftness") : 0,
        gestureResistance: Math.min(2, value(settings, "gestureResistance") * (value(settings, channel + "GestureResistance") ?? 1)),
        springFrequency: value(settings, "springFrequency"),
        gestureSettleFactor: value(settings, "gestureSettleFactor"),
        gestureDistanceSensitivity: value(settings, "gestureDistanceSensitivity"),
        gestureFlickSensitivity: value(settings, "gestureFlickSensitivity"),
        gestureDeviceFactors: {
            touchDistance: value(settings, "gestureTouchDistanceFactor"),
            touchFlick: value(settings, "gestureTouchFlickFactor"),
            touchpadDistance: value(settings, "gestureTouchpadDistanceFactor"),
            touchpadFlick: value(settings, "gestureTouchpadFlickFactor")
        },
        gestureHoldDuration: Math.round(value(settings, "gestureHoldDuration")),
        pinchZoom: value(settings, "pinchZoom"),
        pinchTwist: value(settings, "pinchTwist"),
        pinchPan: value(settings, "pinchPan"),
        gestureVelocitySmoothing: value(settings, "gestureVelocitySmoothing"),
        gestureDistanceTiming: value(settings, "gestureDistanceTiming"),
        gestureVelocityTiming: value(settings, "gestureVelocityTiming"),
        gestureExitFactor: value(settings, "gestureExitFactor"),
        ambientAmplitude: spatial && !economy && value(settings, "ambientEnabled") ? Math.min(0.08, 0.03 * strength * base.ambient * dessert.ambient) : 0,
        staggerMs: spatial ? value(settings, "stagger") * base.stagger * dessert.stagger : 0,
        timelineEntryRotation: spatial && ["dock","sheet"].includes(channel) && choice==="timeline" ? value(settings,"timelineEntryRotation") : 0,
        transitionTracks: timelineTransitionTracks(settings, channel, spatial),
        durations: durations, curves: curves
    };
}
