# PhyRC 2027 Phase 1 | 두 로봇의 티셔츠 착의

<p>
<a href="docs/research/PhyRC_2027_Presentation.pdf"><img src="docs/research/figures/go-slides.png" height="46" alt="English presentation, 22 slides, PDF"></a>
<a href="docs/research/PhyRC_2027_Technical_Report.pdf"><img src="docs/research/figures/go-paper.png" height="46" alt="English technical report, 6 pages, PDF"></a>
</p>

**Leonard Yoon**　개인 연구　/　IEEE ICRA 2027 공식 경진대회　/　Cornell EmPRISE Lab × KAIST RIRO Lab

**과제**　두 대의 Stretch 4로 테이블 위 티셔츠를 집어 앉은 마네킹에 입히기  
**개발 범위**　Isaac Sim 시연 수집, RGB-D 인식, 두 로봇의 협력 제어, 정책 학습과 제출

[![S02 개발 배치 18207. 14.90초 픽업, 40.30초 양손 앞 정렬, 66.50초 왼손목 시험 통과, 79.20초 오른손 진입 시도](docs/research/figures/s02.jpg)](https://cdn.jsdelivr.net/gh/leonyoon-3dai/PhyRC_2027_phase1@5cdb5fff387150025640c350d0e868175677eb2e/docs/initial-experiment/cp3-dec14/media/s02-18207.mp4)

- **S02 결과**　평균 점수와 득점 속도 기준 **공동 14위**. 제출 시각 반영 후 [공식 26위 / 35팀](https://emprise.cs.cornell.edu/phyrc/challenge-2027/)
- **비공개 배치 3개**　평균 **5.00 / 50점**, 착의 성공 **0 / 3**
- **제출 정책**　RGB-D 기하 제어와 소형 MLP. 외부 모델 호출 없이 Python과 NumPy로 20 Hz 실행
- **후속 연구**　[12월 22일 시작한 RSI 시연 수집](rsi50/README.ko.md). 양손목 지지 이후 재파지와 소매 통과 검증

<p>
<a href="https://cdn.jsdelivr.net/gh/leonyoon-3dai/PhyRC_2027_phase1@5cdb5fff387150025640c350d0e868175677eb2e/docs/initial-experiment/cp3-dec14/media/s02-18207.mp4"><img src="docs/research/figures/go-demo.png" height="33" alt="S02 영상"></a>
<a href="https://github.com/leonyoon-3dai/PhyRC_2027_phase1/tree/17615ec4a55a4005e0f1b1c9dfe1ec520093119e/participant/score_first"><img src="docs/research/figures/go-source.png" height="33" alt="제출 코드"></a>
<a href="https://emprise.cs.cornell.edu/phyrc/challenge-2027/"><img src="docs/research/figures/go-result.png" height="33" alt="공식 순위"></a>
<a href="https://leonayoon-phyrc-2027-rsi-50.static.hf.space/"><img src="docs/research/figures/go-lab.png" height="33" alt="RSI 갤러리"></a>
</p>

## 01　과제와 채점

| 과제 | 판정 기준 | 배점 |
|---|---|---:|
| 픽업 | 같은 집게로 파지 부위를 5 cm 이상 들어 3초 유지 | 5 |
| 소매 통과 | 손목과 손끝이 각 소매 밖으로 나온 상태 | 5 × 2 |
| 어깨와 위팔 | 첫 소매 반대편 어깨 통과, 좌우 위팔을 소매가 각각 덮은 상태 | 5 × 3 |
| 목과 앞뒤 방향 | 머리의 목둘레 통과, V넥 정면 방향 유지 | 10 × 2 |

**최종 착의**　양손이 서로 다른 소매로 나오고 머리 통과와 앞뒤 정렬을 동시에 0.5초 유지. 손목 지지와 팔꿈치 접근은 제어용 중간 지표.

**평가 조건**　비공개 배치 3개 평균. 배치당 시뮬레이션과 추론 합계 900초. CP3 셔츠와 마네킹 사이 마찰계수 0.5.

<p>
<a href="docs/competition/EVALUATION.md#score-items"><img src="docs/research/figures/go-rules.png" height="33" alt="평가 규칙"></a>
</p>

## 02　S02 제출 정책

[![머리 카메라의 몸판과 밑단 분리, 유효 깊이 역투영, 손목 시점 보정, 시험 상승 후 천 확인](docs/research/figures/signal.jpg)](docs/research/README.md#control)

| 단계 | 관측과 제어 |
|---|---|
| 밑단 검출 | RGB-D 5개 시점. 파란 몸판보다 80 mm 넘게 가까운 노란 띠에서 폭 370 mm 초과 680 mm 미만 구간 선별 |
| 양쪽 파지 | 폭 방향 1%, 99% 지점에서 바깥으로 14 mm 이동. 150 mm 시험 상승 후 각 집게 반경 63 mm 안의 천 표본 25개 이상 확인 |
| 운반과 회전 | V넥 방향으로 회전 경로 선택. 실측 집게 위치에 따라 마네킹의 왼손과 오른손을 맡을 로봇 결정 |
| 손목 진입 | 시연에서 추출한 손끝 기준 자세 추종. MLP가 진입 초기에 베이스와 승강 명령 보정 |
| 지지 시험 | 손목 위아래의 천과 반대편 집게의 실측 이동 확인. 왼손이 얕게 걸리면 시점을 바꿔 재진입 |

**로컬 실행 18207**　63.85초에 왼손 재진입. 66.50초에 반대 집게가 5.27 mm 이동해 시험 통과. 150초까지 양손목 동시 지지 미확인.

<p>
<a href="docs/research/README.md#control"><img src="docs/research/figures/go-mlp.png" height="33" alt="제어 구현"></a>
<a href="docs/research/README.md#experiments"><img src="docs/research/figures/go-review.png" height="33" alt="실험 분석"></a>
</p>

## 03　시연에서 제어기로

[![집게의 실측 자세는 기하 제어의 기준 경로로 사용하고 동작 선택 시점은 MLP 학습에 활용](docs/research/figures/pipeline.png)](docs/research/README.md#control)

| 개발 단계 | S02에 반영한 내용 |
|---|---|
| GPT-6.3 Astra 직접 조작 | 카메라, 깊이 요약, 집게 상태를 보고 1~4개 동작 구간 선택. 구간당 1~20틱 실행 후 재관측 |
| 기준 경로 추출 | V9.26의 왼손 진입 21쌍과 오른손 진입 21쌍, V9.25의 왼손 대체 경로 7쌍. 각 자세에 두 집게의 상대 위치와 회전 기록 |
| MLP v3 학습 | 시드 18207의 시연 13건을 원본 12그룹으로 묶어 298개 판단 선별. 입력 61개, 학습 은닉 유닛 8개, 동작 4종 |
| 제출 시 실행 | 진입 초기 12틱, 유효한 관측 이력, 목표 거리 9 mm 초과 100 mm 미만, 신뢰도 0.60 이상과 단계별 허용 조건 적용 |

[![V9.26 손목 진입 시연에서 추린 정렬, 상승, 유지, 복구 예시](docs/research/figures/wrist.jpg)](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/latest.html#v9-26-18207)

**시간과 개입 범위**　V9.26 손목 진입 62회에서 응답 대기 평균 **16.18초**, 동작 평균 **0.40초**. S02 로컬 실행에서는 3,000틱 중 MLP 호출 **211회**, 명령 보정 **53회**.

<p>
<a href="https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/latest.html"><img src="docs/research/figures/go-gallery.png" height="33" alt="시연 73건"></a>
<a href="docs/research/README.md#collection"><img src="docs/research/figures/go-data-link.png" height="33" alt="수집 방법"></a>
</p>

## 04　시연 데이터와 분기 이력

[![11월 Pilot 02와 25, 12월 Atlas 261과 V9.26의 서로 다른 수집 조건](docs/research/figures/data.jpg)](docs/research/README.md#collection)

**[실행 원장](phase1/runs.csv) 616행**　11월 6일부터 S02 접수까지의 시연, 재생, 중단, 정책 실험. 10월 수동 조작과 12월 22일 이후 RSI는 별도 보존.

| 계열 | 원장 | 데이터와 용도 |
|---|---:|---|
| E와 사람 지시 | 35 | 재생을 제외한 신규 전이 8,346개. 명령과 집게 실측값 대조 |
| Pilot | 45 | 본 실행 43건과 재시도 2건. 기록 검사 통과 42건에서 신규 전이 23,184개 |
| Atlas | 350 | 기록 검사 통과 292건, 전이 38,184개. 저장점 이후의 조작 비교 |
| Studio | 6 | 사람 시연 27,633전이. 행동 복제 학습 5건과 검증 1건 |
| 초기 정책 | 4 | CNN 2종, π0.5, SmolVLA의 픽업 비교 |
| CP3 집중 실험 | 176 | 시연 73건, 정책 실행 103건. 손목 진입과 재파지 분석 |

[![신규 전이 중 E07 계열 65.7%, Pilot 09 계열 64.4%. Atlas 기록 전이 중 26번 계열 87.2%. MLP 학습 판단은 정렬 53, 상승 88, 유지 114, 복구 43개](docs/research/figures/statistics.png)](docs/research/README.md#audit)

**데이터 편중**　Atlas 26 계열에서 33,298전이 발생. 픽업 학습과 검증은 같은 원본의 분기를 한 그룹으로 묶어 분리.

<p>
<a href="phase1/runs.csv"><img src="docs/research/figures/go-runs.png" height="33" alt="실행 원장"></a>
<a href="docs/research/README.md#audit"><img src="docs/research/figures/go-verify.png" height="33" alt="통계 재집계"></a>
</p>

## 05　공식 결과와 상위 팀 비교

| 공식 순위 | 제출자 | 평균 점수 | 점수/초 | 착의 성공 |
|---:|---|---:|---:|---:|
| 1 | jiaming-wang / LoopRUA | 50.00 | 0.3933 | 3/3 |
| 2 | eminmeydanoglu / ITU Aksoy Lab | 50.00 | 0.1634 | 3/3 |
| 3 | xtli312 / Style3D | 35.00 | 0.1631 | 2/3 |
| 14 | hiwe0305 | 5.00 | 0.0000 | 0/3 |
| 15 | puxiao0927 / Five Sleeves | 5.00 | 0.0000 | 0/3 |
| **26** | **leonyoon / S02** | **5.00** | **0.0000** | **0/3** |

**평균 점수와 득점 속도 기준 공동 14위**　14~28위 15팀 모두 5.00점, 0.0000점/초. 제출 시각을 반영한 [공식 순위](https://emprise.cs.cornell.edu/phyrc/challenge-2027/)는 35팀 중 26위. 득점 속도 계산에서 픽업 점수 제외.

| 근거 | 양손 진입 이후의 조작 |
|---|---|
| **LoopRUA 논문** | 뒷밑단을 얼굴까지 이동. 한 집게는 뒤 목둘레, 다른 집게는 소매 담당. 신체 부위별 천의 위치와 가시성에 따라 단계 재선택 |
| **ITU 공개 영상** | 재생 10.4초 전후 양팔 사이 목둘레 부근을 다시 파지. 10.8초에 한 주먹, 11.2초에 두 주먹 노출. 천의 정확한 겹과 제어 방식은 미확인 |
| **S02 로컬 실행** | 왼손 재진입 이후 오른손 지지 미확인. 양팔 이송 단계에 진입하지 못함 |
| **별도 시연 V9.29** | 양손목 지지 후 두 집게로 밑단을 팔꿈치 쪽으로 이송. 첫 소매 0점 |

<p>
<a href="https://arxiv.org/abs/2612.40549"><img src="docs/research/figures/go-loop.png" height="33" alt="LoopRUA 논문"></a>
<a href="https://www.linkedin.com/feed/update/urn:li:activity:7539425878750130176/"><img src="docs/research/figures/go-itu.png" height="33" alt="ITU 영상"></a>
</p>

## 06　손목 지지와 몸판 이송

[![제어 설정 13개에서 시작 상태별 왼손목 지지 시간 비교](docs/research/figures/matched.png)](docs/research/README.md#experiments)

**지지 판독**　같은 제어 설정 13개에서 왼손목 지지 0.5초 충족은 R12 복원 12건, R13 복원 0건, 정상 시작 0건. 가림에 따른 미판독과 실제 이탈을 구분할 독립 라벨 부족

[![V9.29 팔꿈치 접근. 오른쪽 밑단은 어깨 쪽으로 21 mm 전진했고 오른쪽 몸판은 10 mm, 왼쪽 몸판은 23 mm 후퇴](docs/research/figures/effect.jpg)](https://cdn.jsdelivr.net/gh/leonyoon-3dai/PhyRC_2027_phase1@5cdb5fff387150025640c350d0e868175677eb2e/docs/initial-experiment/cp3-dec14/media/v9-29-18207.mp4)

- **몸판 정체**　V9.29에서 오른쪽 밑단과 몸판의 전진량 차이 **31 mm**. 집게 간격은 252 mm에서 186 mm로 감소. 파지 유지 중에도 몸판 후퇴
- **후속 재파지**　v37 A044에서 중앙 윗단과 인접한 천은 상승했으나 중앙 아랫단은 정체. B058에서도 상하단 이동 차이 관찰. 두 실행 모두 픽업 5점

[설정별 실행 기록](docs/research/README.md#experiments)　[팔 방향 변위 기록](docs/initial-experiment/v9.ko.md#advance50)　[재파지 실험](rsi50/README.ko.md)

## 07　Agentic Robotics와 월드 모델

[![후속 연구안. 에이전트의 동작 후보를 월드 모델로 선별하고 시뮬레이터에서 측정해 가설 수정](docs/research/figures/proposal.png)](docs/research/README.md#validation)

| 구분 | 연구 내용 | 판단 기준 |
|---|---|---|
| **실행 기록**　RSI | 두 환경의 조작 결과를 비교해 실패 원인과 다음 동작 기록. 12월 24일 분기와 중단 포함 104건 보존 | 집게 이동, 인접 몸판의 동반 이동, 정지 후 중앙 아랫단 전진 |
| **제안**　상태 추정 | 최초 손목 진입과 지지 유지를 분리. 가림 상태에서는 다른 카메라로 재관측 | 오진입률, 지지 누락률, 판정 지연 |
| **제안**　에이전트 실험 | 실패 원인별로 한 조건씩 변경. 같은 저장점에서 후보 선별 후 미사용 배치에서 처음부터 검증 | 첫 소매 득점, 복구 횟수, 전체 실행 시간 |
| **제안**　월드 모델 | 짧은 RGB-D 이력과 후보 동작으로 정지 후 몸판 변위와 지지 손실 예측. 검증 순서 선정에 활용 | 변위 오차, 유망 동작 누락률, 실제 시뮬레이션 절감 시간 |

<p>
<a href="docs/research/README.md#validation"><img src="docs/research/figures/go-trial.png" height="33" alt="검증 설계"></a>
<a href="docs/research/README.md#references"><img src="docs/research/figures/go-research.png" height="33" alt="연구 자료"></a>
</p>

## 08　개발 일정

| 2026년 한국 시간 | 시도 | 다음 단계의 근거 |
|---|---|---|
| 10.22~11.03 | Isaac Sim 구축, 키보드와 브라우저 원격 조작 | RGB-D 누락 점검, 명령과 실측값 동기화 |
| 11.06~11.16 | E05 첫 픽업, E07 공동 운반, 사람 지시 기반 미세 조작 | 정지 명령 뒤의 잔류 이동 확인 |
| 11.22~11.27 | Pilot 02 한 팔 우선 시연 20점, Pilot 25 밑단 재파지 | 반대팔 이탈로 양손 우선 진입 시도 |
| 11.30~12.07 | Atlas 병렬 분기, 머리 뒤 이송 연습 | 집게와 천의 이동 차이 확인 |
| 12.07~12.13 | Studio 시연, BC-001 제출, 픽업 정책 4종 | 시드 42에서 첫 73초 모두 파지 실패. RGB-D 기반 위치 제어로 전환 |
| 12.14~12.15 | V3 세 배치 픽업, V9 손목 조작 | 손 가림과 실제 지지를 구별할 이동 시험 도입 |
| **12.16** | S01에 왼손 재진입 추가. **17:02 S02 최종 접수** | [Codabench 1115746](docs/initial-experiment/score-first-log.ko.md#codabench-1115746) |
| 12.22~12.24 | 후속 RSI 두 환경에서 재파지 탐색 | A045와 B059 중단 지점까지 [보존](https://huggingface.co/datasets/leonayoon/phyrc-2027-rsi-recovery-20261224) |

<p>
<a href="docs/ARCHIVE.md#chronology"><img src="docs/research/figures/go-chrono.png" height="33" alt="개발 일지"></a>
</p>

[실험 환경](docs/competition/SETUP.md)　[정책 인터페이스](docs/competition/POLICY.md)　[제출 기록](docs/initial-experiment/final.ko.md)　[보관 자료](docs/ARCHIVE.md)　[이전 README](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/8add0b9733188e9dc60c25be74ea3fc9700e4292/README.md)
