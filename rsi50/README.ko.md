# 착의 RSI v31

[클린 서버 복원](RECOVERY.ko.md)　[갤러리](https://leonayoon-phyrc-2027-rsi-50.static.hf.space/)　[HF 1차 백업](https://huggingface.co/datasets/leonayoon/phyrc-2027-rsi-recovery-20261224)

2026-12-24 기준. CP3 개발 시드 18207, 마찰계수 0.5, 두 독립 환경. Ultra가 시연별 동작을 선택하고 Python이 20Hz에서 관측과 명령을 기록한다.

| 위치 | 역할 |
|---|---|
| [ab_launch.py](ab_launch.py), [runner.py](runner.py) | 실행본 해시 확인, A/B 독립 실행, 물리 저장점과 부모 관측 대조 |
| [actor.py](actor.py), [ab_operator.py](ab_operator.py) | RGB-D 다섯 시점에서 조작 선택, 실행 직전 제약 확인 |
| [direct_open.py](direct_open.py), [rear_route.py](rear_route.py) | 지정된 두 분기에서 오른쪽 집게 개방, 팔 위에서 중앙 윗단 재파지 |
| [arm_evidence.py](arm_evidence.py), [forearm_progress.py](forearm_progress.py) | 실제 벌어짐, 양팔 덮임, 밑단과 몸판의 팔꿈치 방향 이동 구분 |
| [strategy_director.py](strategy_director.py), [ab_learning.py](ab_learning.py) | 정체 원인, 분기와 후속 검증 기록 |
| [publish.py](publish.py) | 진행 상황과 검증 영상 게시 |

## 1차 복원 기준

| 환경 | 종료 기록의 저장점 | 다음 시연 |
|---|---|---|
| A | A041 27틱 | A042 |
| B | B053 89틱 | B054 |

- 종료 및 오류 기록 94건 중 A024는 오류로 분류한다. A042와 B054부터는 추가 백업 범위다.
- 첫 관측에서 양팔 덮임과 왼쪽 파지가 안정적이면 오른쪽만 연다. 분리와 덮임 유지 확인 후 뒤로 물러나 위에서 두 손목 사이의 노란 윗단을 노린다.
- 재파지 후 파란 몸판이 집게를 따라가며 왼쪽 밑단이 팔꿈치로 전진하는지 확인한다. 손목 덮임, 하중 지지, 소매 통과와 점수는 따로 기록한다.
- 전체 착의 성과는 처음부터 끊김 없이 수행한 CP3 한 회차에서 검증한다. 저장점에서 이어진 점수는 합산하지 않는다.
