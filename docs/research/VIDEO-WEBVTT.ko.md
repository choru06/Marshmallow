# 영상 외부 WebVTT 평문 자막

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. [W3C WebVTT](https://www.w3.org/TR/webvtt1/) 및 [MDN](https://developer.mozilla.org/en-US/docs/Web/API/WebVTT_API/Web_Video_Text_Tracks_Format)의 시각/구간 규격과 [VLC 외부 자막](https://docs.videolan.me/vlc-user/en/support/faq/faqwindows.html) 사용 패턴을 비교했다. 경쟁 플레이어 직접 실행은 하지 않았다. 기존 영상 플레이어의 SRT, 싱크, 크기, 중첩, A-B 검토 기능에 VTT를 같은 선택/표시 경로로 연결한다.

지원: 로컬 UTF-8 BOM/CRLF, WEBVTT 헤더, cue ID, MM:SS.mmm 및 HH:MM:SS.mmm(0~99시간), ASCII space/tab, NOTE, 일반 위치 설정 및 STYLE/REGION 메타데이터는 평문 표시 정책상 무시, 기본 태그 제거, 화자명 보존, 여섯 entity 1회 decode. SRT의 문자 그대로 표시 정책은 유지. VTT는 배치/CSS/ruby 표현/인라인 타임스탬프/라이브 타임스탬프 매핑을 완전 구현하지 않는다. 타임스탬프 매핑 및 인라인 타임스탬프는 명시적 오류. 알 수 없는 태그는 평문 그대로. Qt의 Text.PlainText 유지. 최대 2MiB, 5000 cue, 1000자, 동시 4개, 헤더 포함 10001 블록. 동일 inode/경로 검증, 교체/링크/FIFO 차단. 순서와 끝 exclusive 경계 동일.

## 검증
기준 video_core blob 2e432fa316ba6345fd039d00d966d09efeeb8f05 로컬과 일치. CPython 3.13.5 신규 5개 테스트 기준 모두 실패(하위 테스트 포함 failures=6/errors=3), 후보 5개 통과. 원격 기존 overlap 6개와 subtitle budget 4개도 동일 blob으로 재현하여 총 15/15. 5000 cue 동일 SRT/VTT: cue·interval index 전체 일치, 147059개 playback position 결과 동일. 5 warmup+31 교차 표본 생성시간 p50/p95 SRT 15.758/17.311ms, VTT 20.473/21.125ms. 동일한 index이지만 실제 프레임 지연이나 경쟁 제품 속도 측정은 아니다.

기존 #1385 SRT whitespace PR과 parser 주변 수정이 겹치므로 병합 시 해당 PR의 SRT separator/timing 수정 보존 필요. 이번 PR은 SRT 본체를 그대로 유지한다. CI에 신규 순수 테스트 등록, 기존 Qt decode 테스트에 VTT 표시 경로 추가. 전체 clone DNS 실패 및 PySide6 없음; Qt/전체 CI 미검증 Draft.
