# 자동 시연 수집 시도 · 20261106-astra-dressing-continue-001

**종료 검토:** 사용자 요청으로 수집 전략을 바꾸며 제어기가 SIGTERM을 보냈습니다. 253전이 부모 재실행 +132전이 새 모델 행동 +1전이 중립 정리를 보존했습니다. 최종 공식 5점·success=false이며 13번째 호출 사용량은 미확정입니다. [종료 원인·신규 구간·사용량 검토](../../reviews/20261106-astra-dressing-continue-001.ko.md)

[전체 수집 기록](../../README.ko.md) · [구조화 요약](manifest.json) · [전체 행동 기록](decisions.jsonl) · [사용한 기본 프롬프트](prompt.txt)

실행 상태는 **interrupted**, 원본 출처는 `gpt`입니다. 완료 상태와 과제 성공은 아래에서 따로 기록합니다.

## 실행 조건과 시간

| 항목 | 기록 |
|---|---|
| 기록 시작 UTC | 2026-11-06T04:20:36Z |
| 기록 종료 UTC | 2026-11-06T04:34:37Z |
| 이전 시도 | 20261106-astra-pickup-hold5-001 |
| 재시도 사유 | recorded_action_prefix_then_fresh_actor |
| 출처 그룹 | 20261106-astra-pickup-methods |
| 요청 모델 / 추론 설정 | gpt-6-astra / ultra |
| 전체 실제 경과 시간 (초) | 840.451 |
| Actor 호출 합계 (초) | 344.641 |
| 환경 요청·응답 합계 (초) | 428.806 |
| 시뮬레이션 시간 (초) | 19.300 |
| 저장 전이 수 | 386.000 |
| 응답 확인 전이 수 | 386.000 |
| 모델 호출 시도 수 | 13.000 |
| 완료한 결정 구간 수 | 12.000 |
| 파일 완료 상태 | true |
| 데이터 정합성 검사 | true |
| 학습 데이터 승인 | unreviewed |
| Actor 호출 방식 | exec |
| 한 호출의 최대 계획 구간 수 | 2.000 |
| 한 계획의 최대 제어 step 수 | 20.000 |

Actor 호출 시간은 공개 입력 저장·요청 전송·응답 처리 등 호출 경로를 측정합니다. 방식에 따라 Docker/CLI 시작이 호출 안에 들어가거나 상주 서버 준비 시간으로 분리됩니다. 내부 모델 추론 시간만 별도로 측정한 값은 아닙니다. 모델이 판단하는 동안 물리 시간은 멈추며 실제 경과 시간과 시뮬레이션 시간은 다릅니다. 세부 요청 프로세스 시간에도 CLI 처리·네트워크·서버 대기·생성이 함께 포함됩니다.

## 토큰 사용량의 범위

`actor_usage`는 thread별 관측 누계를 합친 값입니다. 결정의 `usage`는 원본 CLI 누계이며, 호출별 증가량은 `usage_accounting.incremental_usage`입니다. 캐시 입력은 입력의 부분집합이고 추론 출력은 출력의 부분집합이므로 열들을 다시 합산하지 않습니다.

전체 호출 사용량 확정: **false** · 기록한 호출 수: 13.

일부 호출 사용량이 미확정입니다. 아래는 확인한 관측 누계이며, 실패·중단 호출의 미확정 사용량을 0으로 채우지 않습니다.

미확정 호출 인덱스: 12.

| 입력 | 캐시 입력 | 캐시 쓰기 입력 | 출력 | 추론 출력 |
|---:|---:|---:|---:|---:|
| 748672 | 638336 | 0 | 7225 | 5821 |

중복 누계는 추가 사용량 0으로 처리하고, 역행한 누계는 미확정으로 보존합니다. 새 thread는 별도로 집계합니다. 토큰 기록은 화폐 비용이나 청구서가 아닙니다.

## 리뷰 정지 조건

목표 누적 점수 50.000 · 감시 상태 `collector_ended_before_gate` · 수집기 상태 `interrupted`.

마지막 관측 점수 5.000 · 응답 확인 step 385.

`review_ready`는 정지 조건에 따라 실행을 마치고 리뷰할 준비가 된 상태입니다. 50점·착의 성공이나 학습 데이터 승인을 뜻하지 않습니다. 공식 점수와 success는 아래 평가 결과로 확인합니다.

## 공식 평가 결과

평가 유효성 `true` · 누적 점수 **5.000 / 50** · 착의 success **false** · rate 상태 `no_contact` · 최종 rate 미측정/해당 없음 points/s.

누적 50점, 착의 success, 정상 파일 종료와 데이터 정합성은 서로 다른 상태입니다. 접촉 전 `no_contact`의 rate는 0점/초로 바꾸지 않습니다.

| 단계 | 획득 점수 / 최대 | 획득 시각 (episode 초) |
|---|---:|---:|
| 파지·들기 | 5.000 / 5 | 12.300 |
| 첫 소매 | 0.000 / 5 | 미측정/해당 없음 |
| 반대 어깨 | 0.000 / 5 | 미측정/해당 없음 |
| 두 번째 소매 | 0.000 / 5 | 미측정/해당 없음 |
| 왼쪽 위팔 | 0.000 / 5 | 미측정/해당 없음 |
| 오른쪽 위팔 | 0.000 / 5 | 미측정/해당 없음 |
| 목 통과 | 0.000 / 10 | 미측정/해당 없음 |
| 앞면 방향 | 0.000 / 10 | 미측정/해당 없음 |

## 단계 획득 경로

점수 획득은 [평가 이벤트](score-events.jsonl)에서 같은 physics tick끼리 묶었습니다. 같은 시각에 인정된 항목의 내부 순서는 추정하지 않습니다. 착의 success는 점수 획득과 별도로 기록합니다.

| 순서 | episode 시간 (초) | 전이 경계 step | 누적 점수 변화 | 같은 시각의 항목 변화 |
|---:|---:|---:|---:|---|
| 0 | 12.300 | 246 | 0.000→5.000 | 파지·들기 0.000→5.000 |

평가 clock 0초에 대응하는 공개 simulation clock은 1.525초입니다. 두 시계를 같은 절대 시각으로 혼동하지 않습니다.

별도 success 이벤트 수: **0**. 평가 유효성: `true`.


## 원본 관측 화면

지정된 공개 카메라의 저장 RGB 픽셀입니다. 시작은 첫 `obs`, 종료는 마지막 `next_obs`입니다. 이미지 합성이나 내부 상태 기반 장면 재구성 없이 원본 픽셀로 PNG를 저장했습니다.

| 카메라 | 시작 | 종료 |
|---|---|---|
| `overview` | [![시작 overview](images/initial-overview.png)](images/initial-overview.png) | [![종료 overview](images/final-overview.png)](images/final-overview.png) |
| `robot_0_wrist` | [![시작 robot_0_wrist](images/initial-robot_0_wrist.png)](images/initial-robot_0_wrist.png) | [![종료 robot_0_wrist](images/final-robot_0_wrist.png)](images/final-robot_0_wrist.png) |
| `robot_1_wrist` | [![시작 robot_1_wrist](images/initial-robot_1_wrist.png)](images/initial-robot_1_wrist.png) | [![종료 robot_1_wrist](images/final-robot_1_wrist.png)](images/final-robot_1_wrist.png) |
| `robot_0_head` | [![시작 robot_0_head](images/initial-robot_0_head.png)](images/initial-robot_0_head.png) | [![종료 robot_0_head](images/final-robot_0_head.png)](images/final-robot_0_head.png) |
| `robot_1_head` | [![시작 robot_1_head](images/initial-robot_1_head.png)](images/initial-robot_1_head.png) | [![종료 robot_1_head](images/final-robot_1_head.png)](images/final-robot_1_head.png) |

시작 관측 시각 1.525초 · 종료 관측 시각 20.825초 (공개 simulation clock).

<a id="recording"></a>

https://github.com/user-attachments/assets/19967cb2-325b-4613-812c-c4e51c3e10f1

저장된 20 Hz `obs` 중 386프레임을 순서대로 사용했습니다. 재생은 **4.0배 느리게** (5.000 fps), 실제 대기 시간·모델 호출 지연은 영상에 들어가지 않습니다. 종료 `next_obs`는 위 PNG에서 확인합니다.

## 결정과 실행 순서

아래 근거는 모델 최종 JSON의 짧은 행동 설명입니다. 시각적 평가는 행동 전 관측에 대한 판단이며, 그 행동의 실행 후 성공 라벨로 사용하지 않습니다. 공식 점수는 별도의 평가 결과입니다.

행동의 각 행은 로봇 0·1 순서이며 열은 `전진, 왼쪽 이동, 반시계 회전, 리프트, 팔 신장, 손목 yaw, pitch, roll, gripper`입니다. 앞 8개는 정규화 속도이고 gripper는 닫기 `+1`, 열기 `-1`, 의도 유지 `0`입니다.

이 시도는 **고정 행동 목록의 개방형 실행(open-loop)**을 사용할 수 있도록 구성했습니다. 한 모델 응답의 여러 구간을 순서대로 실행하며 목록 중간에 새 모델 판단이나 관측 조건 분기를 수행하지 않습니다. 20Hz 저장과 각 구간의 최신 관측 기록이 모델의 20Hz 피드백을 뜻하지 않습니다. 모델 입력 관측 시각과 구간 실행 직전 관측 시각을 따로 표시합니다.

### 기록된 행동의 재실행 구간

원본 `20261106-astra-pickup-hold5-001`의 행동 253전이를 새 환경에서 다시 실행했습니다. 이 구간에는 새 모델 호출이 없고 관측·평가를 새로 기록했습니다. 정확한 물리 상태 복원이나 독립적인 새 시연으로 집계하지 않습니다. 원본 step 대응과 실제 행동은 `decisions.jsonl`의 `replayed_segment`에 있습니다.

### 결정 0 · 들기 · `act`

입력 관측 14.175초 · Actor 호출 16.707초 · 시각적 판단 `uncertain`.

계획 `20261106-astra-dressing-continue-001:call-00000` · 모델 호출 인덱스 0 · 계획 구간 1/1 · 이 구간에서 모델 호출 `true`.

실행 직전 최신 관측 14.175초.

공개 입력 저장 0.109초 · 요청 프로세스 16.598초 · 결과 해석 0.000초.

호출 사용량 상태 `observed` · 이번 증가량 입력 16652 / 출력 445 토큰.

최종 응답의 행동 설명: Robot 0 appears to pinch the yellow hem. Lift slightly while preserving grip to check whether cloth follows; robot 1 holds at the empty table.

요청 행동:

```json
[[0, 0, 0, 0.15, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0, 0, 0, 0]]
```

실행 구간 step **[253, 257)** · 요청 4 step / 실제 4 step · 환경 요청·응답 5.118초.

실제 적용 행동:

```json
[[0.0, 0.0, 0.0, 0.15000000596046448, 0.0, 0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]]
```

### 결정 1 · 들기 · `act`

입력 관측 14.375초 · Actor 호출 36.948초 · 시각적 판단 `progressing`.

계획 `20261106-astra-dressing-continue-001:call-00001` · 모델 호출 인덱스 1 · 계획 구간 1/1 · 이 구간에서 모델 호출 `true`.

실행 직전 최신 관측 14.375초.

공개 입력 저장 0.106초 · 요청 프로세스 36.842초 · 결과 해석 0.000초.

호출 사용량 상태 `observed` · 이번 증가량 입력 24620 / 출력 857 토큰.

최종 응답의 행동 설명: The hem appears to follow robot 0’s rising fingertips. Continue a small lift while robot 1 begins moving laterally toward the shirt table for a supporting grasp.

요청 행동:

```json
[[0, 0, 0, 0.1, 0, 0, 0, 0, 0], [0, -0.8, 0, 0, 0, 0, 0, 0, 0]]
```

실행 구간 step **[257, 263)** · 요청 6 step / 실제 6 step · 환경 요청·응답 7.256초.

실제 적용 행동:

```json
[[0.0, 0.0, 0.0, 0.10000000149011612, 0.0, 0.0, 0.0, 0.0, 0.0], [0.0, -0.800000011920929, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]]
```

### 결정 2 · 접근 · `act`

입력 관측 14.675초 · Actor 호출 30.640초 · 시각적 판단 `progressing`.

계획 `20261106-astra-dressing-continue-001:call-00002` · 모델 호출 인덱스 2 · 계획 구간 1/1 · 이 구간에서 모델 호출 `true`.

실행 직전 최신 관측 14.675초.

공개 입력 저장 0.112초 · 요청 프로세스 30.528초 · 결과 해석 0.000초.

호출 사용량 상태 `observed` · 이번 증가량 입력 33024 / 출력 636 토큰.

최종 응답의 행동 설명: The hem remains near robot 0’s fingertips while the surrounding cloth rises. Hold that grip and move robot 1 diagonally toward the space between the tables for supporting access.

요청 행동:

```json
[[0, 0, 0, 0, 0, 0, 0, 0, 0], [0.2, -0.8, 0, 0, 0, 0, 0, 0, 0]]
```

실행 구간 step **[263, 283)** · 요청 20 step / 실제 20 step · 환경 요청·응답 21.391초.

실제 적용 행동:

```json
[[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [0.20000000298023224, -0.800000011920929, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]]
```

### 결정 3 · 접근 · `act`

입력 관측 15.675초 · Actor 호출 18.606초 · 시각적 판단 `progressing`.

계획 `20261106-astra-dressing-continue-001:call-00003` · 모델 호출 인덱스 3 · 계획 구간 1/1 · 이 구간에서 모델 호출 `true`.

실행 직전 최신 관측 15.675초.

공개 입력 저장 0.105초 · 요청 프로세스 18.501초 · 결과 해석 0.000초.

호출 사용량 상태 `observed` · 이번 증가량 입력 41210 / 출력 424 토큰.

최종 응답의 행동 설명: Robot 1’s head view shows an open aisle between the tables. Advance diagonally through it toward the shirt while robot 0 holds the raised hem steady.

요청 행동:

```json
[[0, 0, 0, 0, 0, 0, 0, 0, 0], [0.8, -0.6, 0, 0, 0, 0, 0, 0, 0]]
```

실행 구간 step **[283, 303)** · 요청 20 step / 실제 20 step · 환경 요청·응답 21.613초.

실제 적용 행동:

```json
[[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [0.800000011920929, -0.6000000238418579, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]]
```

### 결정 4 · 접근 · `act`

입력 관측 16.675초 · Actor 호출 27.175초 · 시각적 판단 `progressing`.

계획 `20261106-astra-dressing-continue-001:call-00004` · 모델 호출 인덱스 4 · 계획 구간 1/1 · 이 구간에서 모델 호출 `true`.

실행 직전 최신 관측 16.675초.

공개 입력 저장 0.108초 · 요청 프로세스 27.066초 · 결과 해석 0.001초.

호출 사용량 상태 `observed` · 이번 증가량 입력 49171 / 출력 636 토큰.

최종 응답의 행동 설명: Move robot 1 farther along the clear aisle toward the shirt’s side and pitch its open gripper downward for pickup. Robot 0 maintains the visible hem grip.

요청 행동:

```json
[[0, 0, 0, 0, 0, 0, 0, 0, 0], [0.8, -0.5, 0, 0, 0, 0, 0.2, 0, 0]]
```

실행 구간 step **[303, 323)** · 요청 20 step / 실제 20 step · 환경 요청·응답 21.705초.

실제 적용 행동:

```json
[[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [0.800000011920929, -0.5, 0.0, 0.0, 0.0, 0.0, 0.20000000298023224, 0.0, 0.0]]
```

### 결정 5 · 접근 · `act`

입력 관측 17.675초 · Actor 호출 28.395초 · 시각적 판단 `progressing`.

계획 `20261106-astra-dressing-continue-001:call-00005` · 모델 호출 인덱스 5 · 계획 구간 1/1 · 이 구간에서 모델 호출 `true`.

실행 직전 최신 관측 17.675초.

공개 입력 저장 0.128초 · 요청 프로세스 28.267초 · 결과 해석 0.000초.

호출 사용량 상태 `observed` · 이번 증가량 입력 57744 / 출력 503 토큰.

최종 응답의 행동 설명: Robot 1 is beside the shirt table with its gripper open. Turn clockwise toward the garment to obtain a supporting-grasp view while robot 0 holds steady.

요청 행동:

```json
[[0, 0, 0, 0, 0, 0, 0, 0, 0], [0, 0, -0.55, 0, 0, 0, 0, 0, 0]]
```

실행 구간 step **[323, 343)** · 요청 20 step / 실제 20 step · 환경 요청·응답 22.039초.

실제 적용 행동:

```json
[[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [0.0, 0.0, -0.550000011920929, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]]
```

### 결정 6 · 접근 · `act`

입력 관측 18.675초 · Actor 호출 38.857초 · 시각적 판단 `progressing`.

계획 `20261106-astra-dressing-continue-001:call-00006` · 모델 호출 인덱스 6 · 계획 구간 1/1 · 이 구간에서 모델 호출 `true`.

실행 직전 최신 관측 18.675초.

공개 입력 저장 0.116초 · 요청 프로세스 38.741초 · 결과 해석 0.001초.

호출 사용량 상태 `observed` · 이번 증가량 입력 66153 / 출력 878 토큰.

최종 응답의 행동 설명: Robot 1 faces the shirt, but its open fingertips remain outside the cloth. Extend and shift along the table toward the accessible hem while robot 0 maintains support.

요청 행동:

```json
[[0, 0, 0, 0, 0, 0, 0, 0, 0], [0, 0.3, 0, 0, 0.3, 0, 0, 0, 0]]
```

실행 구간 step **[343, 355)** · 요청 12 step / 실제 12 step · 환경 요청·응답 13.847초.

실제 적용 행동:

```json
[[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [0.0, 0.30000001192092896, 0.0, 0.0, 0.30000001192092896, 0.0, 0.0, 0.0, 0.0]]
```

### 결정 7 · 접근 · `act`

입력 관측 19.275초 · Actor 호출 37.754초 · 시각적 판단 `progressing`.

계획 `20261106-astra-dressing-continue-001:call-00007` · 모델 호출 인덱스 7 · 계획 구간 1/1 · 이 구간에서 모델 호출 `true`.

실행 직전 최신 관측 19.275초.

공개 입력 저장 0.115초 · 요청 프로세스 37.639초 · 결과 해석 0.000초.

호출 사용량 상태 `observed` · 이번 증가량 입력 74935 / 출력 811 토큰.

최종 응답의 행동 설명: Robot 1’s wrist view shows the blue cloth and yellow hem ahead of its open fingertips. Extend closer while keeping its height fixed and robot 0’s grip steady.

요청 행동:

```json
[[0, 0, 0, 0, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0.25, 0, 0, 0, 0]]
```

실행 구간 step **[355, 365)** · 요청 10 step / 실제 10 step · 환경 요청·응답 11.863초.

실제 적용 행동:

```json
[[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 0.0, 0.25, 0.0, 0.0, 0.0, 0.0]]
```

### 결정 8 · 파지 · `act`

입력 관측 19.775초 · Actor 호출 24.935초 · 시각적 판단 `uncertain`.

계획 `20261106-astra-dressing-continue-001:call-00008` · 모델 호출 인덱스 8 · 계획 구간 1/1 · 이 구간에서 모델 호출 `true`.

실행 직전 최신 관측 19.775초.

공개 입력 저장 0.120초 · 요청 프로세스 24.815초 · 결과 해석 0.000초.

호출 사용량 상태 `observed` · 이번 증가량 입력 83645 / 출력 539 토큰.

최종 응답의 행동 설명: Robot 1’s open fingertips are just short of the blue edge beside the yellow hem. Stop extending and lower slightly to align the cloth between the fingers; robot 0 holds steady.

요청 행동:

```json
[[0, 0, 0, 0, 0, 0, 0, 0, 0], [0, 0, 0, -0.06, 0, 0, 0, 0, 0]]
```

실행 구간 step **[365, 369)** · 요청 4 step / 실제 4 step · 환경 요청·응답 5.242초.

실제 적용 행동:

```json
[[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0, -0.05999999865889549, 0.0, 0.0, 0.0, 0.0, 0.0]]
```

### 결정 9 · 파지 · `act`

입력 관측 19.975초 · Actor 호출 25.835초 · 시각적 판단 `uncertain`.

계획 `20261106-astra-dressing-continue-001:call-00009` · 모델 호출 인덱스 9 · 계획 구간 1/1 · 이 구간에서 모델 호출 `true`.

실행 직전 최신 관측 19.975초.

공개 입력 저장 0.121초 · 요청 프로세스 25.714초 · 결과 해석 0.000초.

호출 사용량 상태 `observed` · 이번 증가량 입력 92074 / 출력 517 토큰.

최종 응답의 행동 설명: The blue edge appears within robot 1’s closing reach. Close its gripper without further approach while robot 0 supports the hem; retention still needs a lift check.

요청 행동:

```json
[[0, 0, 0, 0, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0, 0, 0, 1]]
```

실행 구간 step **[369, 375)** · 요청 6 step / 실제 6 step · 환경 요청·응답 7.292초.

실제 적용 행동:

```json
[[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]]
```

### 결정 10 · 파지 · `act`

입력 관측 20.275초 · Actor 호출 27.040초 · 시각적 판단 `uncertain`.

계획 `20261106-astra-dressing-continue-001:call-00010` · 모델 호출 인덱스 10 · 계획 구간 1/1 · 이 구간에서 모델 호출 `true`.

실행 직전 최신 관측 20.275초.

공개 입력 저장 0.120초 · 요청 프로세스 26.920초 · 결과 해석 0.000초.

호출 사용량 상태 `observed` · 이번 증가량 입력 100494 / 출력 560 토큰.

최종 응답의 행동 설명: Robot 1’s fingers are still closing near the folded blue edge. Complete closure in place before testing retention, while robot 0 keeps supporting the hem.

요청 행동:

```json
[[0, 0, 0, 0, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0, 0, 0, 1]]
```

실행 구간 step **[375, 379)** · 요청 4 step / 실제 4 step · 환경 요청·응답 5.326초.

실제 적용 행동:

```json
[[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]]
```

### 결정 11 · 들기 · `act`

입력 관측 20.475초 · Actor 호출 20.676초 · 시각적 판단 `uncertain`.

계획 `20261106-astra-dressing-continue-001:call-00011` · 모델 호출 인덱스 11 · 계획 구간 1/1 · 이 구간에서 모델 호출 `true`.

실행 직전 최신 관측 20.475초.

공개 입력 저장 0.121초 · 요청 프로세스 20.555초 · 결과 해석 0.000초.

호출 사용량 상태 `observed` · 이번 증가량 입력 108950 / 출력 419 토큰.

최종 응답의 행동 설명: Robot 1’s fingers have narrowed around the edge, but retention is unconfirmed. Lift slightly and retract a little to check whether cloth follows, while robot 0 holds steady.

요청 행동:

```json
[[0, 0, 0, 0, 0, 0, 0, 0, 0], [0, 0, 0, 0.12, -0.05, 0, 0, 0, 0]]
```

실행 구간 step **[379, 385)** · 요청 6 step / 실제 6 step · 환경 요청·응답 7.600초.

실제 적용 행동:

```json
[[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 0.11999999731779099, -0.05000000074505806, 0.0, 0.0, 0.0, 0.0]]
```

### 호출 실패 · 결정 12

오류 종류 `KeyboardInterrupt` · 사용 시간 11.071초.

SIGTERM

공개 입력 저장 0.122초 · 요청 프로세스 10.948초 · 결과 해석 미측정/해당 없음초.

이 실패 호출의 사용량은 미확정이며 0으로 기록하지 않습니다.

수집기 정지: `interrupted` · 중립 명령 1 step.

## 종료 오류

`KeyboardInterrupt`: SIGTERM

## 검수와 후속 판단

현재 데이터 승인은 `unreviewed`입니다. 형식과 시간 정합성 검사를 통과해도 시연의 유용성이나 착의 성공을 보장하지 않습니다.

이 페이지의 원본 파일 SHA256과 생성 파일 SHA256은 [manifest.json](manifest.json)에 있습니다. 실행 실패도 같은 run ID와 부모 시도 관계로 보존합니다. 공개 범위는 카메라, 최종 행동 응답, 시간, 평가 요약입니다.

[개발 피드백과 변경 근거](../../feedback/2026-11-06.jsonl)
