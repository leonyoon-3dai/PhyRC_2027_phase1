# CP3 실험 종료 기록 · 2026년 12월 16일

[시연 영상 73개](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/latest.html) · [정책 실험 영상 113개](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/policy.html) · [실행별 기록](score-first-log.ko.md) · [개발 영상 비교](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/index.html)

**최종 제출은 S02(접수 1115746)다.** 왼손을 놓친 뒤 다시 접근하는 동작이 개선됐다. 양쪽 손목을 동시에 유지한 채 소매를 통과하는 과정은 0초부터 검증한 정책에서 재현하지 못했다. 후속 연습에서 추가 소매 득점이 없어 실험과 제출을 종료했다.

## 제출 결과를 읽는 기준

| 후보 | 개발 배치와 검증 범위 | 로컬 관측 | 접수 기록 |
|---|---|---|---|
| [S01](score-first-log.ko.md#codabench-1115451) | 42·26385는 파지 구간 30초, 18207은 150초 | 세 배치 모두 파지 5점. 18207에서 손목 유지 미확인 | 1115451. S02 접수 후 대체 취소 |
| [S02](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/policy.html#s02-18207) | 18207만 0초부터 150초 | 14.90초 파지, 재접근 1회 후 66.50초 왼손 지지 시험 통과. 오른손과 소매 통과 미확인. 총 5/50점 | [1115746](score-first-log.ko.md#codabench-1115746). 17시 02분 15초 KST 접수 |

S02는 RGB-D 관측을 이용하는 제어기와 소형 MLP v3를 결합했다. 접수한 ZIP을 다시 받아 원본과 대조했다. 파일 29개, 90,229바이트이며 형식 검사 오류는 0건이었다. 17시 03분에 확인한 대회 상태는 채점 중이었다. 위의 점수는 개발용 로컬 채점 결과다. S02의 다른 두 배치, 독립 보류 배치와 900초 검증은 실시하지 않았다.

## 무엇을 배웠나

| 구간 | 시도와 관찰 |
|---|---|
| [V1–V8](from-demos-to-submission.ko.md) | RGB-D 파지와 운반, 회전 중 집게 간격, 좌우 이동과 재진입을 비교했다. 천이 손을 가리면 영상 한 장으로는 손목 지지를 판단하기 어려웠다. |
| [V9–V10](score-first-log.ko.md#v9) | 밑단을 벌리고 한 손씩 진입한 뒤 반대편 조작에도 유지되는지 검사했다. V9.26 개발 18207에서는 95.65초에 양쪽 지지를 확인하고 54.35초 동안 팔꿈치 방향을 시도했다. [V9.29](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/latest.html#v9-29-18207)와 V10에서는 장력 완화, 집게 해제, 재파지와 협업을 비교했다. |
| [R01–R04](score-first-log.ko.md)와 후속 정책 | RGB-D 제어 단독, MLP, ACT, SmolVLA를 비교했다. 이후 저장 자세에서 진입 시점과 방향을 바꾸고 MLP 학습 자료를 갱신했다. |
| [R70](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/policy.html#approach-5391bc929c98)과 [R82](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/policy.html#approach-184461d98e37) | R70의 왼손 지지 21초 자세를 복원해 R82에서 반대 손 진입과 팔꿈치 접근을 연습했다. 영상, 제어기의 지지 시험, 소매 채점은 각각 별도로 기록했다. |
| [R88](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/policy.html#approach-a6d6f035d882) 이후 | R88 제어기에서 최장 0.55초 동시 지지를 기록했다. 독립 영상 판독에서 동시 지지는 미확인이며 추가 소매 점수는 0점이었다. 복원 상태에서 옷감의 다른 부분을 잡는 시도도 추가 득점으로 이어지지 않았다. |

## 보존 범위

시연 목록에는 초기 비교 18건과 V9·V10 55건이 있다. 정책 목록 113건에는 앞서 중단한 R190·R290·R388과 마지막 R90·R191·R291·R389의 부분 영상 7건이 포함된다. 중단된 실행은 채점하지 않았다. 복원 연습의 진단 결과는 제출 점수에서 제외했다. 비교 영상 1개는 별도다.

공개 저장소에는 코드, 테스트, 실험 원장, 영상과 판독 기록을 남겼다. 권한이 필요한 원본 관측, 행동 기록, 학습 자료와 모델, 제출 ZIP, 복원 목록 및 오프라인 갤러리는 비공개 HF 보관소에서 관리한다. 오프라인 갤러리는 전체 압축을 풀고 `CP3/START.html`을 연다. 원본 복원에는 실행별 목록의 스냅샷을 사용한다. 기본 복원 지점은 V8이다.
