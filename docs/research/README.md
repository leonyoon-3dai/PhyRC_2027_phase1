# PhyRC 2027 Phase 1 | 제어 구현과 실험 기록

[첫 화면](../../README.md)　[영문 발표자료 원본](https://raw.githubusercontent.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/research/PhyRC_2027_Presentation.pdf)　[영문 기술보고서 원본](https://raw.githubusercontent.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/research/PhyRC_2027_Technical_Report.pdf)　[공식 결과](https://emprise.cs.cornell.edu/phyrc/challenge-2027/)

[제출 코드](#control)　[시연 수집](#collection)　[데이터 검증](#audit)　[실험 결과](#experiments)　[후속 연구](#validation)　[참고 자료](#references)

<a id="control"></a>

## 01　제출 코드와 제어 주기

**[S02 소스 17615ec](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/tree/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first)**　[최종 제출 확인](../initial-experiment/score-first-log.ko.md#codabench-1115746)　[개발 배치 영상](https://cdn.jsdelivr.net/gh/leonyoon-3dai/PhyRC_2027_phase1@5cdb5fff387150025640c350d0e868175677eb2e/docs/initial-experiment/cp3-dec14/media/s02-18207.mp4)

| 계층 | 주기 | 입력과 출력 |
|---|---:|---|
| 공개 정책 | 20 Hz | RGB-D 5개 시점, 로봇 자세, 이전 명령을 읽고 두 로봇에 명령 1쌍 출력 |
| 저수준 제어 | 60 Hz | 정책 한 스텝당 구동기 갱신 3회 |
| 물리 계산 | 240 Hz | 정책 한 스텝당 물리 계산 12회 |

[패키지 진입점](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/recovery_package.py#L17-L24)에서 R70의 MLP v3 가중치와 왼손 재진입 정책 결합.

```python
return RecoveryPolicy(model=WristMLP(*PARAMS))
```

**명령 형식**　`float32[2, 9]`. 로봇별 전진, 횡이동, 베이스 회전, 승강, 팔 신축, 손목 yaw, pitch, roll, 집게 순서. 정규화 범위 `[-1, 1]`.

### 밑단 위치와 양쪽 파지 확인

![왼쪽부터 머리 영상, 몸판, 노란 띠, 손목 시점, 시험 상승](figures/signal.jpg)

| 함수 | 연산 | 거절 조건 예시 |
|---|---|---|
| [colors, cloud](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/policy.py#L24-L45) | 유효 깊이와 RGB 차이로 몸판, 테두리, 테이블 분리. 카메라 점을 월드 좌표로 변환 | 깊이 무효, 비유한 값, 0 이하 |
| [find_hem](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/policy.py#L47-L81) | 몸판 중앙보다 80 mm 넘게 앞쪽, 높이 차 60 mm 미만인 띠의 폭 방향 1%, 99% 지점 추출 | 표본 30개 미만, 화면 경계 접촉, 폭 370 mm 이하 또는 680 mm 이상 |
| [wrist_corner](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/policy.py#L84-L97) | 손목 시점의 국소 표본으로 재정렬. 양쪽 끝에서 각각 바깥쪽 14 mm가 집게 중심 | 국소 표본 15개 미만 |
| [follows](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/policy.py#L100-L105) | 시험 상승 후 집게와 파란색 또는 노란색 천 사이의 거리 계산 | 63 mm 미만인 표본이 25개 미만 |

[카메라 모델](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/policy.py#L1-L45)　256 × 256 영상의 중심 127.5 px, 초점거리 `f = 128 / tan(35°)`. 아래는 연산을 한 점과 한 집게 기준으로 정리한 코드.

```python
xyz = np.array([(u - 127.5) * z / f, (v - 127.5) * z / f, z])
near_jaw = np.linalg.norm(cloth_world - jaw_world, axis=1) < 0.063
follows = near_jaw.sum() >= 25
```

### 운반과 손목 진입

1. [운반과 방향 전환](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/offline_policy.py#L50-L95)　테이블 위 V넥 방향으로 경로 선택. 실제 집게 위치로 좌우 손 대응 갱신
2. [기준 배열](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/trajectory_refs.py)　V9.26의 왼손 21행, 오른손 21행, V9.25 대체 진입 7행. 한 행은 두 집게의 한 쌍. 좌우 주 경로의 경계 자세는 동일
3. [목표 추종](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/offline_entry.py#L386-L405)　착용자 좌표계의 손끝에 기준 변위를 더해 목표 생성. 위치 오차에 비례한 속도를 제한하고 베이스 회전 보상

```python
v = 4.*(self.goal[i]-self.pos[i])
v *= min(1., self.speed/max(np.linalg.norm(v), 1e-8))
local = v @ self.axes.T @ self.geo.rot(b)
local[:2] += omega*np.array([y, -x])
```

### MLP v3의 학습과 개입 조건

[![V9.26 손목 진입 시연에서 추린 정렬, 상승, 유지, 복구 예시](figures/wrist.jpg)](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/latest.html#v9-26-18207)

| 구성 | 실제 구현 |
|---|---|
| [관측 특징](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/wrist_mlp.py#L34-L79) | 손마다 15개. 집게와 손끝의 3축 변위, 닫기 명령, roll 목표, 손가락 간격, 천 두 겹의 위치와 가시성 |
| [시간 특징](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/wrist_mlp.py#L62-L79) | 현재 30개, 4틱 전과의 차이 30개, 유효 이력 1개. 시각이 불연속이면 이력 삭제 |
| [학습](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/wrist_prior_fit.py#L94-L133) | 클래스별 가중치 균형, 클래스 내 원본별 균형. 전 배치 300회, 학습률 0.15, 가중치 감쇠 0.015 |
| [추론](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/wrist_mlp.py#L81-L97) | 61입력, tanh 은닉 8개, 4출력. 학습 파라미터 532개. 저장 규격 16개 중 나머지 은닉 8개는 0으로 채움 |

**[적용 조건](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/measured_entry.py#L266-L317)**　`age < 12`, `0.009 < distance < 0.100` m, 유효 이력, 최대 확률 0.60 이상. 지지 시험 중이거나 이미 지지를 확인한 손은 제외. 해당 단계에서 허용한 동작만 반영.

| 판단 | 학습 건수 | 현재 로봇의 명령 변화 |
|---|---:|---|
| align | 53 | 정렬 중 베이스 3축에 0.85 적용 |
| lift | 88 | 상승 중 양수 승강 명령에 1.12 적용 |
| preserve | 114 | 왼손 지지 또는 당김 단계에서 베이스와 승강에 0.80 적용 |
| recover | 43 | 정렬 보정 2회 이후 손이 밖에 있을 때, 집게 높이 하한을 지키며 승강 명령에서 0.006 차감 |

**정렬 라벨 53개**는 학습 표본. **명령 보정 53회**는 S02 로컬 실행에서 네 출력 전체의 반영 횟수.

### 지지 시험과 왼손 재진입

- [손목 관측](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/offline_entry.py#L16-L93)　손목 위아래에 천이 보이는지 확인. 반대 집게를 안쪽으로 7.5 mm 움직여 실제 이동량 5~10 mm 확인
- **해석 한계**　이동량은 시험 동작이 수행됐다는 근거. 힘 센서 측정값이나 소매 통과 라벨과 구분
- **양손 지지**　양쪽 시험을 마치고 동시 지지가 11개 관측에서 연속 유지. 관측 사이 10구간에 해당하는 0.50초
- [S02 추가 경로](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/recovery_entry.py#L60-L136)　왼손이 얕게 걸리면 시야 재확인. 최근 45틱 안의 접촉과 두 집게 거리 조건을 확인한 뒤 `LEFT[18]`에서 재시도. 수평축별 최대 21 mm 보정

| [S02 로컬 실행 18207](../initial-experiment/score-first-log.ko.md#s02-18207) | 기록 |
|---|---|
| 14.90초 / 30.25초 | 픽업 5점 / 회전 시작 |
| 40.30초 / 44.25초 | 양손 앞 정렬 / 왼손 진입 시작 |
| 62.70초 / 63.85초 | 시점 변경 / 두 축 −6.3 mm, −14.0 mm 보정, 간격 +9 mm, 반대 손목 roll −53° |
| 66.20~66.50초 | R1 안쪽 5.27 mm 이동, 왼손 시험 통과 |
| 70.35초 / 150초 | 왼손 지지 기록 / 오른손 지지 미확인, 5점 종료 |

<a id="collection"></a>

## 02　시연 수집과 학습 표본

[초기 수집 방법](../data-pipeline/collection.ko.md)　[관측 예시](../data-pipeline/visuals.ko.md)　[Pilot 자료](../gallery/pilot45/README.ko.md)　[Atlas 기록](../archive/atlas-collection-history.ko.md)　[Studio](../active/episode-studio.ko.md)

| 방식 | 조작 주체 | 데이터 활용 |
|---|---|---|
| 초기 원격 조작 | 사람이 키보드와 브라우저로 조작 | 카메라 인식과 명령 동기화 점검 |
| E, M1, B | 모델 직접 조작과 사람의 방향 지시 | 미세 이동, 정지 뒤 오차, 행동 재생 분기 |
| Pilot, Atlas | 초기화와 복원, 사람 지시를 포함한 분기 | 한 팔 우선과 양손목 우선 전략 비교 |
| Studio | 사람의 연속 시연 | 행동 복제와 픽업 구간 선별 |
| CP3 V9 | GPT-6.3 Astra가 관측 뒤 짧은 동작 선택 | 기준 경로, 동작 의도 라벨, 실패 사례 |

**[기록 형식](../competition/DATA.md)**　초기 `policy.hdf5`에는 현재 관측, 18차원 명령과 다음 관측을 전이별로 저장. V9에서는 관측 경계 `T+1`개와 명령 `[T,2,9]` 기록. 150초 실행은 3,001개 관측과 3,000쌍의 명령.

**[V9.26 직접 조작](../initial-experiment/capacity.ko.md#v9-26)**　5개 영상, 시점별 16 × 16 깊이 요약과 로봇 실측값 사용. 모델 응답 대기 중 물리 진행 정지. 각 구간을 실행한 뒤 집게와 천의 위치 재측정.

| V9.26 개발 배치 18207 | 수치 |
|---|---:|
| 시뮬레이션 / 경과 시간 | 150초 / 170분 31초 |
| 판단 횟수 / 응답 대기 비중 | 262회 / 60.5% |
| 손목 진입 구간 | 판단 62회, 동작 24.85초, 대기 1,003.2초 |
| 손목 진입 한 번의 평균 | 동작 0.401초, 대기 16.18초 |

**라벨 예시**　[V9.26](../initial-experiment/score-first-log.ko.md#v9-26-18207) 스텝 908 이상 916 미만의 상승 동작은 8틱. 시작 시점 908과 4틱 전 904의 특징으로 `lift` 1건 생성. 실행 후 프레임은 결과 판독에 사용.

**원본 구분**　V9.25 분기의 공통 재생 구간 1,360틱 제외. 부모와 같은 그룹으로 처리. 13개 기록에서 12그룹, 판단 298건. 동일 개발 배치 안의 학습 결과로 한정.

[시연 73건](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/latest.html)　[정책 영상 113건](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/policy.html)　[시연과 정책 비교](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/index.html)　[실험 마감 기록](../initial-experiment/final.ko.md)

<a id="audit"></a>

## 03　원장 재집계

저장소 루트에서 Python 3.9 이상으로 실행. 표준 라이브러리만 사용.

```bash
python docs/research/verify_runs.py --selection docs/initial-experiment/selection.json
```

[집계 코드](verify_runs.py)　[원장 616행](../../phase1/runs.csv)　[학습 구간](../initial-experiment/selection.json)　[Atlas 리셋 대조표](atlas_reset_seeds.csv)

| 기준 | 확인 결과 |
|---|---|
| 단위 | 1전이는 0.05초 동안 명령 한 쌍을 적용한 구간. `capture_qc`는 파일 검사 결과. `local_raw` 공란은 미확인 |
| 분기 | `ref`, `run_id`, `parent_run`으로 최초 실행까지 추적. 전이가 없는 중간 부모도 계보에 포함 |
| 신규 전이 | E 8,201개, 사람 지시 145개, Pilot 23,184개. 재생 앞부분 제외, 안정화 구간 포함 |
| Atlas | 28개 원본 중 26번 계열에 통과 기록 264/292건, 전이 33,298/38,184개. 원장의 신규 전이 필드는 공란 |
| 리셋 대조 | Atlas 최초 시작 28건 중 13건에서 원장과 리셋 검토 기록의 시드 불일치. 서로 다른 시드는 각각 11개와 9개. 원본 값 유지 |
| 정책 영상 | 접수 시점 원장 103건. 종료 시점 목록 113건에 중단 영상 7건 포함. 집계 시각과 포함 범위가 다름 |
| 실험 A | 픽업 학습 8계열 6,658전이, 검증 1계열 2,000전이. Studio 학습분 5,440전이 |

공개 범위는 코드, 영상, 원장과 판독 기록. 초창기 10월 수동 조작과 12월 24일 RSI 보존본은 별도 집계. CP3 원시 관측과 학습 가중치, 제출 ZIP은 [접근 제한 자료](../initial-experiment/final.ko.md). 위 명령은 공개 메타데이터 통계만 재현. 아래 손목 지지 시간은 실행별 판독 기록에서 별도 추출.

<a id="experiments"></a>

## 04　로컬 비교와 공식 평가

### 픽업

- [Studio 행동 복제](../first-submission/data.ko.md)　연속한 명령 27,627쌍 중 25,486쌍이 동일. 가중 검증 MSE가 정지 기준 0.14533에서 0.10094로 감소
- [집게 전환](../table-pickup-pilot/README.md)　필요한 208번 중 93번 적중. 불필요한 전환 279번
- **초기 비교**　기존 CNN과 선별 CNN, π0.5, SmolVLA가 시드 42에서 각각 첫 73초 동안 파지 실패. 단일 배치의 정책별 1회 기록
- [RGB-D 전환](../initial-experiment/from-demos-to-submission.ko.md)　V3에서 개발 배치 3개 모두 픽업. 파지 직후 천이 따라오는지 직접 확인

### 손목 진입

![3개 시작 상태에서 공통 13개 설정의 손목 지지 시간](figures/matched.png)

**시험 후 왼손 지지 최장 연속 시간**　단위 초. 각 값은 해당 실험의 판독 기록으로 연결. 배치 18207에서 R12는 44.20초, R13은 45.20초의 서로 다른 물리 상태.

| 설정 | R12에서 60초 | R13에서 60초 | 정상 시작 90초 |
|---|---:|---:|---:|
| R14 | [9.35](../initial-experiment/score-first-log.ko.md#approach-89bb91debbb7) | [0.00](../initial-experiment/score-first-log.ko.md#approach-cb1e5d811d9a) | [0.00](../initial-experiment/score-first-log.ko.md#offline-14-18207) |
| R15 | [6.65](../initial-experiment/score-first-log.ko.md#approach-45504ed5194d) | 기록 없음 | [0.00](../initial-experiment/score-first-log.ko.md#offline-15-18207) |
| R16 | [6.45](../initial-experiment/score-first-log.ko.md#approach-b54499f3c684) | 기록 없음 | [0.00](../initial-experiment/score-first-log.ko.md#offline-16-18207) |
| R17 | [8.80](../initial-experiment/score-first-log.ko.md#approach-7a037db3d366) | [0.00](../initial-experiment/score-first-log.ko.md#approach-3adf8dfb5dbf) | [0.00](../initial-experiment/score-first-log.ko.md#offline-17-18207) |
| R18 | [4.70](../initial-experiment/score-first-log.ko.md#approach-d92dfc088fa7) | [0.00](../initial-experiment/score-first-log.ko.md#approach-4577f386a020) | [0.00](../initial-experiment/score-first-log.ko.md#offline-18-18207) |
| R19 | [0.00](../initial-experiment/score-first-log.ko.md#approach-2ac528f66b91) | [0.00](../initial-experiment/score-first-log.ko.md#approach-5d1fe936767f) | [0.00](../initial-experiment/score-first-log.ko.md#offline-19-18207) |
| R20 | [4.55](../initial-experiment/score-first-log.ko.md#approach-8a8f51011c1a) | [0.00](../initial-experiment/score-first-log.ko.md#approach-ce3982af1bb9) | [0.00](../initial-experiment/score-first-log.ko.md#offline-20-18207) |
| R21 | [5.75](../initial-experiment/score-first-log.ko.md#approach-75f6f4961f66) | [0.00](../initial-experiment/score-first-log.ko.md#approach-a13be2bb9f2b) | [0.00](../initial-experiment/score-first-log.ko.md#offline-21-18207) |
| R22 | [17.35](../initial-experiment/score-first-log.ko.md#approach-1fb4800bb35b) | [0.00](../initial-experiment/score-first-log.ko.md#approach-85ab880ff3a2) | [0.15](../initial-experiment/score-first-log.ko.md#offline-22-18207) |
| R23 | [6.75](../initial-experiment/score-first-log.ko.md#approach-475088407178) | [0.00](../initial-experiment/score-first-log.ko.md#approach-bf80e3024292) | [0.00](../initial-experiment/score-first-log.ko.md#offline-23-18207) |
| R24 | [13.25](../initial-experiment/score-first-log.ko.md#approach-c5cbeefd1fe9) | [0.00](../initial-experiment/score-first-log.ko.md#approach-c2080437ab7b) | [0.00](../initial-experiment/score-first-log.ko.md#offline-24-18207) |
| R25 | [7.65](../initial-experiment/score-first-log.ko.md#approach-4b611a42d649) | [0.00](../initial-experiment/score-first-log.ko.md#approach-58682dd64602) | [0.00](../initial-experiment/score-first-log.ko.md#offline-25-18207) |
| R26 | [25.60](../initial-experiment/score-first-log.ko.md#approach-2d9468555b3c) | [0.00](../initial-experiment/score-first-log.ko.md#approach-35edf686630d) | [0.00](../initial-experiment/score-first-log.ko.md#offline-26-18207) |
| R27 | [6.00](../initial-experiment/score-first-log.ko.md#approach-421e76dc2e15) | [0.00](../initial-experiment/score-first-log.ko.md#approach-59d393d63c7b) | [0.00](../initial-experiment/score-first-log.ko.md#offline-27-18207) |
| R28 | [5.95](../initial-experiment/score-first-log.ko.md#approach-4c169a4eadca) | [0.00](../initial-experiment/score-first-log.ko.md#approach-ebb035578b9c) | [0.00](../initial-experiment/score-first-log.ko.md#offline-28-18207) |

- **공통 13개 설정**　R15와 R16 제외. 0.5초 이상은 R12에서 12/13, R13과 정상 시작에서 각각 0/13. 중앙값 6.75초, 0초, 0초
- **초기 비교 4종**　R14 기하 제어, R15 MLP, R16 ACT, R17 SmolVLA. 모두 동시 지지 0.5초 미달. 모델의 우열과 판독기의 오탐률은 추정 불가
- **가중치 비교**　R67~R74의 네 쌍 중 세 쌍에서 v3의 왼손 지지 증가. 마지막 쌍은 18.35초에서 4.80초로 단축. 8회 모두 양손 동시 지지 미달
- **분석 범위**　공통 설정의 복원 민감도 비교. 서로 다른 물리 상태, 관찰 길이와 가림 조건 때문에 시작 시각 1초 차이의 단독 효과로 해석하기 어려움

### 팔꿈치 접근

[V9.26](https://cdn.jsdelivr.net/gh/leonyoon-3dai/PhyRC_2027_phase1@5cdb5fff387150025640c350d0e868175677eb2e/docs/initial-experiment/cp3-dec14/media/v9-26-18207.mp4)　95.65초에 동시 지지 0.5초 충족. 마지막 30초에 R1 경로 길이 318.9 mm, 어깨 방향 순전진 24.3 mm. R0는 474.8 mm 이동, 순전진 −0.9 mm.

[V9.29](https://cdn.jsdelivr.net/gh/leonyoon-3dai/PhyRC_2027_phase1@5cdb5fff387150025640c350d0e868175677eb2e/docs/initial-experiment/cp3-dec14/media/v9-29-18207.mp4)　121~124초와 마지막 5초의 팔 방향 좌표 중앙값 비교. 오른쪽 밑단 +21 mm, 오른쪽 몸판 −10 mm, 왼쪽 몸판 −23 mm. 가시 영역의 변위이므로 동일한 천 입자의 이동이나 장력으로 해석하기 어려움.

### 제출 이력

| 2026년 한국 시간 | Codabench | 로컬 검증 |
|---|---|---|
| 12.09 22:45 | BC-001 / 1095281 | 배치 42에서 0점 |
| 12.16 14:02 | S01 / 1115451 | 배치 42, 26385에서 30초, 18207에서 150초. 각각 5점 |
| 12.16 17:02 | S02 / 1115746 | 18207에서 150초, 5점. S01 대체 |

### 공식 평가와 동점 구간

| 공식 순위 | 제출자 | 평균 점수 | 점수/초 | 착의 성공 |
|---:|---|---:|---:|---:|
| 1 | jiaming-wang / LoopRUA | 50.00 | 0.3933 | 3/3 |
| 2 | eminmeydanoglu / ITU Aksoy Lab | 50.00 | 0.1634 | 3/3 |
| 3 | xtli312 / Style3D | 35.00 | 0.1631 | 2/3 |
| 14 | hiwe0305 | 5.00 | 0.0000 | 0/3 |
| 15 | puxiao0927 / Five Sleeves | 5.00 | 0.0000 | 0/3 |
| **26** | **leonyoon / S02** | **5.00** | **0.0000** | **0/3** |

**평균 점수와 득점 속도 기준 공동 14위**　14~28위 15팀 모두 5.00점, 0.0000점/초. 제출 시각을 반영한 [공식 순위](https://emprise.cs.cornell.edu/phyrc/challenge-2027/)는 35팀 중 26위. 득점 속도 계산에서 픽업 점수 제외.

비공개 배치별 실패 지점 미공개. 로컬 시험의 왼손 지지 결과는 개발 배치에 한정.

<a id="validation"></a>

## 05　후속 연구 설계

**기존 기록**　[RSI v37](../../rsi50/README.ko.md) / [실험 갤러리](https://leonayoon-phyrc-2027-rsi-50.static.hf.space/) / [복원 절차](../../rsi50/RECOVERY.ko.md) / [12월 24일 보존본](https://huggingface.co/datasets/leonayoon/phyrc-2027-rsi-recovery-20261224)

- 개발 시드 18207에서 A와 B 독립 실행. 완료, 분기, 중단을 포함해 104건 보존. A024 오류, A045와 B059 중단
- A042~A044에서 집게 회수와 중앙 재파지. B057~B058에서 파지 재확인. 저장점에서 얻은 진단 점수는 합산 제외

### 제안 1　손목 지지의 획득과 유지

| 사건 | 관측 | 다음 조작 |
|---|---|---|
| 최초 진입 | 위아래 천 경계, 손끝 관계, 실제 반대 집게 변위 | 물리 시험 후 지지 이력 생성 |
| 지지점에서 복원 | 저장 시점의 집게, 밑단, 몸판 위치와 현재 관측의 차이 | 복원 오차가 작은 경우에만 직전 지지를 잠정 유지 |
| 손목 가림 | 다른 카메라의 주먹 위치와 팔을 덮은 천, 추정 신뢰도 | 다중 시점 재검사. 모호하면 판정 보류 |
| 이탈 의심 | 손끝 재노출, 양쪽 경계 붕괴, 지지 방향과 반대인 변위 | 해당 팔만 재시험하고 반대팔 지지 보존 |

독립 판독자가 다중 시점으로 유지, 이탈, 판독 불가를 구분. 최초 진입과 복원 이후를 나눠 잘못된 단계 전환, 누락, 보류 비중과 결정 시간 측정.

### 제안 2　에이전트의 실험 설계

| 사건 | 기준 동작 | 후보 A | 후보 B | 1차 지표 |
|---|---|---|---|---|
| 픽업 직후 | 동시 상승 | 안정화 대기 | 재파지 | 당김 후 파지 유지 |
| 손목 진입 | 상승 | 재정렬 | 하강 후 재진입 | 지지 시험 통과 |
| 가림 | 반복 시험 | 이력 활용 | 시점 변경 | 잘못된 지지 판정 |
| 팔꿈치 정체 | 밑단 당김 | 장력 완화 | 몸판 재파지 | 정지 후 몸판 전진 |

- **선별**　개발 시작점 최대 12개 × 사건 4종 × 동작 3종. 최대 144개 분기. 사건에 도달하지 못한 경우 별도 기록
- **검증**　미사용 배치 6개에서 기준 정책과 후보를 0초부터 각 1회, 총 12회. 정책 버전과 순서 사전 고정
- **채택 근거**　배치별 첫 소매 득점, 오진입, 복구 횟수, 총 경과 시간. 소규모 예비 검증 후 별도 배치에서 반복

### 제안 3　단기 월드 모델

![월드 모델로 후보를 선별하고 시뮬레이션에서 검증하는 연구 계획](figures/proposal.png)

| 항목 | 설계 |
|---|---|
| 입력 | 최근 RGB-D 특징, 손끝 기준 집게 위치, 파지 상태, 후보 명령과 지속 시간 |
| 예측 | 정지 후 몸판의 팔 방향 변위, 중앙 아랫단 전진량, 기존 손목 지지 손실 확률, 가시성 |
| 검증 대조군 | 현재 상태 유지 예측, 최근접 과거 구간, 무작위 후보 순서 |
| 검증 비용 | 같은 시뮬레이션 예산에서 검증된 개선 건수와 소요 시간 측정. 제외한 후보 일부를 무작위 실행해 누락률 집계 |
| 일반화 | 동일 원본의 모든 분기를 같은 분할에 배치. 학습하지 않은 시작 조건에서 변위 오차와 지지 손실 확률의 보정도 평가 |

월드 모델은 후보 순서 결정에 활용할 연구안. 정책 채택과 득점 확인은 실제 시뮬레이터에서 수행.

<a id="references"></a>

## 06　연구 자료와 구현 경로

| 자료 | 비교 대상 |
|---|---|
| [공식 챌린지](https://emprise.cs.cornell.edu/phyrc/challenge-2027/) / [평가 규칙](https://github.com/rirolab/PhyRC_2027_Challenge/blob/2d949c3addc9c224342bf4b9cafbf164d4dcc4cb/docs/competition/EVALUATION.md) | 3개 배치, 누적 점수와 착의 조건, 제출 시간에 따른 순위 |
| [LoopRUA](https://arxiv.org/abs/2612.40549) | 신체 중심의 관측 범위, 관측 거절 사유, 목둘레와 소매의 역할 분담 |
| [ITU Aksoy Lab](https://www.linkedin.com/feed/update/urn:li:activity:7539425878750130176/) | 공개 영상 10.4~11.2초의 중앙 재파지와 주먹 노출 순서. 재생 시각 기준 |
| [DAgger](https://arxiv.org/abs/1011.0686) | 현재 정책이 실제 방문한 상태에서 교정 시연 추가 |
| [SEEK](https://arxiv.org/abs/2611.33915) / [EmbodiedRSI](https://arxiv.org/abs/2610.10498) | 실행 간 동작 효과 축적과 가설 비교 |
| [TwinTrial](https://arxiv.org/abs/2612.26425) | 정책 순위와 개별 실행 예측의 일치도 분리 평가 |

[개발 일지](../ARCHIVE.md#chronology)　[전체 보관함](../ARCHIVE.md)　[첫 화면](../../README.md)
