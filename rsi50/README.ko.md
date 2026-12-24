# 착의 RSI v37

[클린 서버 복원](RECOVERY.ko.md)　[갤러리](https://leonayoon-phyrc-2027-rsi-50.static.hf.space/)　[HF 복원 데이터](https://huggingface.co/datasets/leonayoon/phyrc-2027-rsi-recovery-20261224)

2026-12-24 기준. CP3 개발 시드 18207, 마찰계수 0.5, 두 독립 환경. Ultra가 시연별 동작을 선택하고 Python이 20Hz에서 관측과 명령을 기록한다.

| 위치 | 역할 |
|---|---|
| [ab_launch.py](ab_launch.py), [runner.py](runner.py) | 실행본 해시 확인, A/B 독립 실행, 물리 저장점과 부모 관측 대조 |
| [actor.py](actor.py), [ab_operator.py](ab_operator.py) | RGB-D 다섯 시점에서 조작 선택, 실행 직전 제약 확인 |
| [direct_open.py](direct_open.py), [rear_route.py](rear_route.py) | 지정된 두 분기에서 오른쪽 집게 개방, 팔 위에서 중앙 윗단 재파지 |
| [arm_evidence.py](arm_evidence.py), [forearm_progress.py](forearm_progress.py) | 실제 벌어짐, 양팔 덮임, 밑단과 몸판의 팔꿈치 방향 이동 구분 |
| [strategy_director.py](strategy_director.py), [ab_learning.py](ab_learning.py) | 정체 원인, 분기와 후속 검증 기록 |
| [publish.py](publish.py) | 진행 상황과 검증 영상 게시 |

## 12월 24일 추가 기록

| 시연 | 확인한 동작 | 남은 문제 |
|---|---|---|
| A042~A043 | 오른쪽 집게를 팔 위로 회수하고 손목 사이에서 윗단 재파지 | 비틀어도 왼쪽 몸판 전진 부족 |
| B054~B057 | 접근 깊이와 집게 각도 수정, 오른쪽 파지 위치를 중앙으로 이동 | B057은 도구 이동만 확인. 하중 지지 미확인 |
| A044 | 두 집게와 인접 몸판의 동시 상승, 왼쪽 우선 이송 | 왼쪽 윗단이 움직여도 중앙 아랫단 정체 |
| B058 | B057의 131틱에서 파지 상태를 독립적으로 재검사 | 상단과 하단의 이동 차이, 왼쪽 집게 후퇴 |
| A045, B059 | 왼손목에 더 가까운 윗단을 목표로 오른쪽 집게 접근 | 각각 45틱과 20틱에 사용자 요청으로 중단. 재파지와 동시 이송 미검증 |

- [파지 깊이 확인](seated_capture.py)과 [동시 상승](paired_lift.py)은 집게 개방, 하중 승인, 소매 득점과 별개로 기록한다.
- [B058 진단](diagnostic_origin.py)은 B057을 일반 분기 후보로 승격하지 않는다.
- A044와 B058은 각각 픽업 5점, 착의 0점이다. 복원 시연 간 점수를 합산하지 않는다.
- [v37 재파지](center_shift.py)는 접근 위치를 왼쪽으로 옮긴다. [이송](paired_lift.py)은 천이 실제로 두 집게를 따라오는지 확인한 뒤 왼쪽 걸림 해소를 우선한다.
- [클린 서버 복원](RECOVERY.ko.md)에서 중단 기록과 재개 절차를 확인한다.
