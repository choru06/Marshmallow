# Kinetic notification — Qt binding reentry

기준 cd6e95371edb592c25500a3e45a91b89a428ec21. 실제 Qt CI [job](https://github.com/choru06/Marshmallow/actions/runs/48476645208/job/148913729808)의 MotionRecipes::test_kinetic_driver_restart_from_running_observer가 running binding loop로 실패했다. runningChanged의 동기 restart가 readonly running: driving의 평가 중 driving을 변경한다. public running을 직접 저장하고 기존 generation/terminal 검사 및 단일 clock을 유지한다. 소비자는 읽기 전용으로 사용해야 한다(기존 readonly 선언은 더 이상 강제하지 못함). 실제 Qt의 기존 회귀를 유지하며 adapter 6/6, 24 assertions. 실제 CI 재실행 결과는 미확정.
