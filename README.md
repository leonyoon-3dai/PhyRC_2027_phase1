# PhyRC 2027 Phase 1

두 대의 Stretch 4로 앉은 마네킹에 티셔츠 입히기

## 착의 RSI 시연 수집

**[A/B 실험 갤러리](https://leonayoon-phyrc-2027-rsi-50.static.hf.space/)**　현재 동작, 분기와 소요 시간, 0초부터 최근 판단 또는 저장 시점까지의 영상. 1배속과 3배속 지원

**목표**　정상 초기화부터 한 회차에서 50/50점과 CP3 `success`를 얻고 종료 자세까지 검증한 시연 수집

- 2026.12.22부터 CP3 개발 시드 `18207`, 마찰계수 0.5에서 A/B 독립 실행
- [v37 조작과 분기](rsi50/README.ko.md)　Ultra가 각 환경의 동작을 판단하고 Python이 카메라 5개의 RGB-D와 로봇 상태를 20Hz로 확인
- [클린 서버 복원](rsi50/RECOVERY.ko.md)　[HF 복원 데이터](https://huggingface.co/datasets/leonayoon/phyrc-2027-rsi-recovery-20261224)　A045와 B059에서 실험 중단. 104건 보존, 마지막 2건은 사후 심사 대기

| 단계 | 진행 근거 | 진행이 막힐 때 |
|---|---|---|
| 픽업과 운반 | 두 모서리가 집게를 따라 올라오고 밑단이 양손 앞에 위치 | 놓친 모서리만 다시 잡고 옷의 방향 확인 |
| 양손 진입 | 같은 밑단의 위아래 두 겹 사이에 양쪽 손끝이 들어감 | 걸린 쪽의 높이와 집게 기울기 조정 |
| 양손목 지지 | 두 시점에서 두 손목 위아래에 천이 보이고 반대 집게가 움직인 뒤에도 양쪽 지지 유지 | 가리면 시점 변경. 한쪽이 빠지면 지지된 쪽을 지키며 재진입 |
| 팔꿈치와 재파지 | 왼쪽 파지를 유지하고 오른쪽 집게로 손목 사이 노란 윗단을 위에서 잡아 몸판과 함께 팔꿈치로 이송 | 집게만 움직이면 당김을 멈추고 잡는 위치 변경 |
| 소매와 목 | 서로 다른 소매 밖으로 양쪽 손목과 손끝이 나오고 목 구멍을 통해 머리와 목이 드러남 | 반대팔의 이탈을 살피며 장력 조절. 어깨, 위팔, V넥 방향 재확인 |

CP3 `success`는 양손의 서로 다른 소매 통과, 목 구멍을 통한 머리와 목의 노출, V넥 정면 방향을 동시에 0.5초 유지했을 때 성립한다.

**저장과 분기**　안정된 자세에서는 천이 가라앉을 시간을 주고 같은 시연을 계속한다. 위험한 동작 전후의 물리 상태와 관측, 부모 실행과 시점을 저장한다. 복원 후에는 저장본의 무결성, 현재 지지, 다음 동작에 대한 천의 반응을 다시 확인한다. 복원 연습의 점수는 합산하지 않는다.

**전략 개선**　종료 후 Ultra가 예상과 실제 움직임을 대조하고, 처음 어긋난 장면과 다음에 바꿀 동작을 기록한다. 같은 실패가 예상되면 새 접근을 설계한다. 양쪽의 교훈을 공유하고 효과가 있었던 방법은 0초부터 재검증한다. 전체 실험에는 시간과 회차 상한을 두지 않는다.

[EmbodiedRSI](https://arxiv.org/abs/2610.10498)의 가설 비교와 [SEEK](https://arxiv.org/abs/2611.33915)의 동작 효과 기록을 참고한다. [2위 ITU Aksoy Lab](https://emprise.cs.cornell.edu/phyrc/challenge-2027/)의 [공개 장면](https://lnkd.in/p/g88XibhU)에서 본 중앙 재파지는 검증할 가설이다.

---

## 공식 제출까지의 개발 기록

2026.10.22 ~ 2026.12.16 KST

| 기간 | 수집과 제어 방식 | 관측 결과와 설계 변경 |
|---|---|---|
| 10.22~10.26 | Isaac Sim 구축, 키보드와 브라우저 조작 | 픽업과 운반 기록. RGB-D 변환 누락을 찾아 행동과 관측의 시점 대조 |
| 11.03 | A10에서 L40S로 이전 | 텍스트 명령과 생중계 점검. 제어 명령과 로봇 상태를 따로 기록 |
| 11.06~11.14 | E 계열. Astra가 공개 관측으로 두 로봇 제어 | E05 첫 픽업 5점, E07 공동 운반. E33~36에서 손목 접근 경로 분기 |
| 11.16 | M1과 B. 사람이 방향을 지정하고 모델이 이동량 결정 | 정지 명령 중에도 로봇이 이동해 명령과 실측 변화 대조 |
| 11.22~11.27 | Pilot. 새 초기화, 행동 재생, 저장 상태 복원 | 한 팔부터 입히다 반대팔 이탈. 양팔을 먼저 받치는 경로로 전환 |
| 11.30~12.07 | Atlas. 병렬 분기와 독립 판독 | 팔꿈치에서 머리 뒤로 진행할 때 집게만 움직이는 현상 확인. 재파지 위치 변경 |
| 12.07~12.09 | Episode Studio. 사람의 시연으로 행동 복제 | 정지 구간의 집게 오작동 확인. 첫 제출 후 픽업만 따로 평가 |
| 12.09~12.13 | 첫 CNN, 선별 CNN, π0.5, SmolVLA | 시드 42의 첫 73초에 네 정책 모두 파지 실패. 영상에서 밑단을 찾아 직접 제어 |
| 12.14 | V1~V8. 운반 중 회전과 집게 간격 보정 | V3에서 세 배치 모두 픽업. 손끝이 가려져도 소매 통과가 확인되지 않아 손목 시험 추가 |
| 12.14~12.16 | V9, V10. 손목 진입과 팔꿈치 접근 | 두 손목 지지 뒤에도 첫 소매 0점. 손목 보정 학습과 저장 자세에서의 연습을 분리 |
| 12.16 | S01에서 S02로 교체 | 왼손 끝에 밑단이 얕게 걸리면 시점을 바꿔 관측하고 마지막 진입 경로 수정 |

**마찰계수**　[공식 설정](https://github.com/rirolab/PhyRC_2027_Challenge/blob/2d949c3addc9c224342bf4b9cafbf164d4dcc4cb/docs/competition/EVALUATION.md)에서 셔츠와 마네킹 사이의 마찰은 CP1의 0에서 [12월 1일 CP2](https://github.com/rirolab/PhyRC_2027_Challenge/commit/9afd513e926a82f1866a4b870135e33faba1358e) 0.35, 12월 4일 CP3 0.5로 변경됐다. 실제 수집은 Pilot과 Atlas 마감까지 0.35, 12월 7일 Studio부터 0.5를 사용했다. 초기 실행의 미확인 값은 비워 두었다.

### Codabench 접수

| 한국 시간 | 제출본 | 접수 번호 | 로컬 검증 |
|---|---|---:|---|
| 12.09 22:45 | BC-001 | 1095281 | 시드 42, 추론 포함 900초 예산. 천에 닿지 않아 0/50 |
| 12.16 14:02 | S01 | 1115451 | 42와 26385에서 각 30초, 18207에서 150초. 모두 픽업 5/50. S02 접수로 취소 |
| 12.16 17:02 | **S02 최종** | **1115746** | 18207에서 150초. 픽업 **5/50**, 첫 소매 0점, 착의 미완료 |

[대회](https://www.codabench.org/competitions/18366/) 접수 확인 당시 S02는 채점 중이었다. 최종 순위 점수와 다른 배치의 S02 결과는 확인되지 않았다.

### 수집 데이터

[실행별 기록 CSV](phase1/runs.csv)　616행. `ref` 또는 `run_id`로 검색하고 `parent_run`과 `parent_step`으로 분기를 추적한다. `local_raw`는 당시 로컬 누적 점수다. 점수 공란은 미채점 또는 미확인이다.

| 자료 | 범위 | 검증과 활용 |
|---|---|---|
| 초기 직접 조작 | 10월 23일 2,419전이, 26일 보존본 4개 수집 묶음 5,571전이 | RGB-D 내보내기 미완료. 두 집계는 별도 보존, CSV 제외 |
| E, M1, B | E 33회 중 기록 검사 31회 통과 | 통과분 24,296전이에서 재생을 뺀 8,201전이. M1과 B는 별도 145전이 추가 |
| Pilot | 본 실행 43회 중 42회 통과, 별도 중단 시도 2회 | 통과분 39,985전이 중 신규 23,184전이. 계획만 있던 33번과 34번 제외 |
| Atlas | 350건 중 292건에 38,184전이 기록 | 새 시작 28회 중 5점 16회, 0점 12회. 나머지 322건은 분기와 시작 실패 포함 |
| Studio | 6회 27,633전이 | 행동 복제 학습 5회 24,139전이, 검증 1회 3,494전이. 픽업 연구에는 닫기 명령이 있는 4회 선별 |
| BC와 픽업 실험 | BC-001과 새 정책 3회 | BC-001의 첫 73초를 재채점해 네 조건 비교 |
| 12.14~16 CP3 | S02 접수 전 종료된 시연 73건, 정책 실험 103건 | 새 실행 83건, 구간 진단 2건, 저장과 분기 연습 91건. 176개 영상과 실행 ID 대조 |

1전이는 관측에서 명령을 한 번 적용해 다음 관측을 얻는 구간이다. `capture_qc`는 기록 검사 결과다. 같은 부모에서 나온 실행에는 공통 구간이 있어 독립 시연 수로 합산하지 않는다.

**원본 보존**　Studio 6회 80.47 GB. Atlas 41,891개 경로에서 중복을 제외한 116.24 GB. CP3 보존본은 명세 172개와 고유 객체 910개, 345.64 GB. Atlas의 별도 복원용 압축본 19개는 중복 가능성이 있어 합산하지 않았다.

### 대표 시연

사진을 누르면 해당 영상이 열린다. 시간은 시뮬레이션 기준이다.

| Pilot 02 | Pilot 25 |
|:---:|:---:|
| [![마네킹 왼손이 소매를 통과한 장면](phase1/media/pilot-02.jpg)][p02] | [![재파지 후 양팔에 걸린 밑단](phase1/media/pilot-25.jpg)][p25] |
| 11.23 한 팔 우선. 누적 **20/50** | 11.26 왼쪽 밑단 재파지. 왼팔은 팔꿈치 부근, 오른팔은 그 아래. **5/50** |
| **Atlas 069** | **V9.29** |
| [![양팔을 따라 이동하는 밑단](phase1/media/atlas-69.jpg)][a69] | [![양손목 지지 뒤 팔꿈치 접근](phase1/media/v9-29.jpg)][v929] |
| 12.02 복원 후 양쪽 밑단을 팔꿈치 방향으로 자동 이동 | 12.16 정상 시작. 두 손목 지지 후 94.15초부터 팔꿈치 접근. **5/50** |
| **Atlas 261** | **Atlas 304** |
| [![정수리에서 뒤쪽으로 집게를 이동](phase1/media/atlas-261.jpg)][a261] | [![머리 뒤쪽으로 노란 테두리를 내리는 장면](phase1/media/atlas-304.jpg)][a304] |
| 12.04 R0가 정수리의 천을 뒤쪽으로 유도 | 12.05 R0를 내리고 R1을 올려 목 뒤로 천을 유도 |

- **Pilot 02 득점**　161번째 전이에 픽업 5점, 661번째에 첫 소매와 반대 어깨로 10점, 698번째에 왼쪽 위팔로 5점 추가. 종료 전 위팔 지지가 풀렸고 목과 두 번째 소매는 미통과
- **Atlas 분기 연습**　3편 모두 저장 자세에서 이어가 별도 점수 없음. 261번과 304번은 사람이 방향을 지정한 구간. 양팔꿈치까지의 완전한 착의와 목 구멍 통과는 검증 보류
- **V9.29 팔꿈치 접근**　114.90~147.00초에 양쪽 노란 밑단은 팔꿈치 90 mm 이내, 파란 천은 130 mm 이내에 위치. 두 집게가 닫혀 있어 팔만으로 지탱하는지 미확인. 첫 소매 0점

### S02 제출 정책

**[S02 전체 영상][s02]**　시드 `18207`의 로컬 실행 `dev18207_50ebd787c5d8`. 시뮬레이션 150초를 3배속으로 재생

| 14.90초 픽업 득점 | 40.30초 밑단 정렬 | 66.50초 왼손목 시험 |
|---|---|---|
| [![테이블 위 양쪽 모서리 들어 올리기](phase1/media/s02-pickup.jpg)][s02] | [![양손 앞으로 밑단 운반](phase1/media/s02-entry.jpg)][s02] | [![왼손목 지지 시험 직후](phase1/media/s02-test.jpg)][s02] |

[제출 패키지][package]의 `load_policy()`가 `RecoveryPolicy(model=WristMLP(*PARAMS))`를 생성한다. 추론은 로컬 Python과 NumPy로 실행한다.

| 처리 순서 | 코드와 수치 |
|---|---|
| [밑단 검출][pixels] | 256×256 RGB-D 5개에서 유효 깊이만 사용. 파란 몸판과 노란 테두리 분리. 픽셀 `(u,v)`와 깊이 `z`를 `((u−127.5)z/f, (v−127.5)z/f, z)`로 역투영. `f = 128/tan(35°)`. 카메라, 집게, 베이스 자세로 월드 좌표 계산 |
| [운반과 회전][loop] | 양쪽 파지 확인 후 운반. 테이블에서 본 V넥의 방향에 따라 회전 경로 선택. 실제 집게 위치로 마네킹 좌우와 카메라를 다시 대응 |
| [손목 특징][features] | 손마다 집게와 손끝 상대 위치, 닫기 명령, 회전, 간격, 천 두 겹의 위치와 가시성 등 15개. 양쪽 현재값 30개, 0.2초 전과의 차이 30개, 이력 유효 여부 1개 |
| [MLP v3 학습][fit] | 시드 18207의 시연 13건, 원본 12그룹에서 판단 298개 선별. 정렬 53, 상승 88, 유지 114, 복구 43. 은닉층 8개를 학습해 나머지 8개는 0으로 채움. `tanh`와 4개 출력의 `softmax` 사용 |
| [명령 보정][gate] | 단계 진입 후 첫 12틱에 목표 거리 9 mm 초과 100 mm 미만, 이력 유효, 예측 확률 0.60 이상, 허용된 동작인 경우에만 보정. 211회 호출 중 53회 적용 |
| [왼손 재진입][recover] | 얕게 걸린 왼손의 접촉과 시야를 재검사. 최근 접촉 자세와 가까우면 `LEFT[18]`에서 재진입. 관측된 틈과 직전 실패 위치를 반영해 두 축 각각 ±21 mm 안에서 이동량 보정 |

**20 Hz 제어 예시**　관측 3,001개에서 명령 3,000쌍을 생성했다. 출력은 유한한 `float32[2,9]`로 확인 후 `[-1,1]`로 제한한다. 각 행은 베이스 전진, 횡이동, 회전, 승강, 팔 신축, 손목 yaw, pitch, roll, 집게 순서다.

```python
# 단계별 허용 조건을 통과한 로봇의 기본 명령만 수정
if intent == "align":
    action[robot, :3] *= 0.85
elif intent == "lift":
    action[robot, 3] *= 1.12
elif intent == "preserve":
    action[robot, :4] *= 0.80
elif intent == "recover" and self.pos[i, 2] > self.tip[i, 2] - 0.164:
    action[robot, 3] -= 0.006
```

- 30.25초 회전 시작, 44.25초 왼손 진입 시작. 62.70초 재검사 후 관측 시점 변경
- 63.85초 `WristRecovery` 실행. 이동 보정 −6.3 mm와 −14.0 mm, 간격 +9 mm, 반대 손목 roll −53°
- 66.20~66.50초 R1 집게가 안쪽으로 5.27 mm 이동. 70.35초 왼손목 지지 기록. 150초까지 양손목 동시 지지 기록 0초
- 로컬 누적 원점수 5/50, 속도 점수 0점/초, `success=false`

[제출 코드 17615ec](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/tree/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first)　접수본과 검증본의 ZIP 일치. 29개 파일, 90,229바이트

`SHA-256 cf426463283bd23847bf3386856da0e7f8d96e8b1c8ae62bc62ae8f94ff6c1f2`

[p02]: https://cdn.jsdelivr.net/gh/leonyoon-3dai/PhyRC_2027_phase1@5cdb5fff387150025640c350d0e868175677eb2e/phase1/media/pilot-02.mp4
[p25]: https://cdn.jsdelivr.net/gh/leonyoon-3dai/PhyRC_2027_phase1@5cdb5fff387150025640c350d0e868175677eb2e/phase1/media/pilot-25.mp4
[a69]: https://cdn.jsdelivr.net/gh/leonyoon-3dai/PhyRC_2027_phase1@5cdb5fff387150025640c350d0e868175677eb2e/phase1/media/atlas-69.mp4
[a261]: https://cdn.jsdelivr.net/gh/leonyoon-3dai/PhyRC_2027_phase1@5cdb5fff387150025640c350d0e868175677eb2e/phase1/media/atlas-261.mp4
[a304]: https://cdn.jsdelivr.net/gh/leonyoon-3dai/PhyRC_2027_phase1@5cdb5fff387150025640c350d0e868175677eb2e/phase1/media/atlas-304.mp4
[v929]: https://cdn.jsdelivr.net/gh/leonyoon-3dai/PhyRC_2027_phase1@5cdb5fff387150025640c350d0e868175677eb2e/docs/initial-experiment/cp3-dec14/media/v9-29-18207.mp4
[s02]: https://cdn.jsdelivr.net/gh/leonyoon-3dai/PhyRC_2027_phase1@5cdb5fff387150025640c350d0e868175677eb2e/docs/initial-experiment/cp3-dec14/media/s02-18207.mp4
[package]: https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/recovery_package.py#L17-L24
[pixels]: https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/policy.py#L24-L64
[loop]: https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/offline_policy.py#L50-L95
[features]: https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/wrist_mlp.py#L28-L86
[fit]: https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/wrist_prior_fit.py#L112-L132
[gate]: https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/measured_entry.py#L266-L317
[recover]: https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first/recovery_entry.py#L82-L120
