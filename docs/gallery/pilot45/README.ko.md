# PhyRC Dressing Pilot 45

## Collection notes

기존 시연 1–45의 데이터셋 식별자는 `phyrc-dressing-pilot-45`입니다. 시연 번호와 부모 계보를 보존합니다. 새 수집에서 같은 번호를 써도 초기 실험을 찾을 수 있도록 데이터셋 식별자와 번호를 함께 기록합니다.

### 시연 25에서 가져올 동작

사용자가 고른 기준은 두 손목과 팔꿈치를 잘 덮은 시연 25입니다. 시연 20을 1,300전이까지 재생하고 R0가 오른쪽을 지지한 채 R1이 왼손 쪽 노란 밑단의 바깥 접힘을 다시 잡았습니다. 1,351전이까지 시험 상승에서 같은 천이 따라왔습니다. 1,988–2,048전이에 왼쪽 가장자리가 줄무늬 전완을 타고 몸통 쪽으로 이동했습니다. 2,346전이에서 왼쪽 가장자리는 팔 굽힘 근처, 오른쪽은 굽힘 아래로 보였습니다. 당시 카메라 검토에서는 손끝과 실제 소매 끝 일부가 가려져 양쪽 소매 통과가 미확인이었습니다. 로컬 평가는 픽업 5/50점, 착의 성공은 false였습니다. 사용자 기준 자세, 카메라 증거, 평가 점수를 각각 기록합니다. [시연 25–27 분석](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/active/20261126-demo25-27-analysis.ko.md)

### 새 초기화부터 비교할 두 가지 방법

- **양끝 지지와 바깥 접힘 재파지.** 테이블에서 두 지지점을 확보한 뒤 각 손 앞의 입구를 확인합니다. 작업 팔을 전진시키는 동안 반대쪽 천을 받치고, 집게를 짧게 들어 같은 접힘이 따라오면 전완을 따라 당깁니다. 시연 13의 496전이와 25의 1,300–1,351전이가 파지 확인의 비교 장면입니다. [1–20 단계별 분석](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/active/20261125-demo1-20-analysis.ko.md)
- **한쪽 손의 실제 출구를 먼저 추적.** 서로 다른 소매를 향하도록 양손을 배치합니다. 한 손의 줄무늬 전완, 손목, 손끝과 연속된 짧은 소매 테두리를 두 시점에서 확인하고 반대 팔로 넘어갑니다. 시연 2의 첫 소매 득점과 시연 45의 가림 해소를 참고합니다. 44에서처럼 집게 롤을 바꾸고 짧게 들어 보는 동작은 턱이 한 겹의 천을 물었는지 모호할 때 씁니다. [44·45의 장면과 관절 기록](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/gallery/20261127-demo44-45-branches/README.md)

### 반복 수집에서 비교할 항목

동일 시드의 두 fresh reset에서 방법을 비교한 뒤 여러 새 초기 배치에서 양쪽 달성 횟수와 전체 시도 수, 달성까지의 시뮬레이션 전이와 실제 시간을 집계합니다. 한쪽 지지를 잃은 횟수, 천이 따라오지 않은 재파지, 같은 손목 앞 반복을 종료 사유와 함께 남깁니다. 분기 시작점과 처음부터 실행한 결과를 구분하고, 동일 부모의 재생 행동은 같은 학습 분할에 둡니다. 양팔 단계가 반복되면 실제 목둘레가 정수리를 지나도록 유도한 뒤 양쪽 어깨 안착과 앞면 방향을 확인합니다. [연구 설계와 평가 계획](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/active/20261126-dressing-policy-research.ko.md)

## Demo videos

5분할 전체 영상은 overview, R1·R0 헤드, R1·R0 손목을 256×256 원래 카메라 크기로 배치합니다. GIF와 MP4 모두 전이 0부터 마지막 보존 전이까지 20 Hz로 재생합니다. 분기의 재생 행동도 포함합니다. 가로 768×세로 552픽셀 모자이크에서 동작을 비교할 수 있고, 256색 GIF의 색상 제한이 느껴지는 장면은 같은 전이의 MP4에서 정지하거나 확대해 볼 수 있습니다. 기록된 43개 번호의 영상과 2개의 계획을 색인에 함께 표시합니다. 39는 중단 경계인 163전이까지입니다. 33과 34는 저장소와 백업에서 종료 기록과 영상을 확인할 수 없습니다. [번호별 기록과 기존 미리보기](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/gallery/README.md)

이번 변환에서 43개 영상에 40,191개의 카메라 관측 경계가 있습니다. 회차별 프레임 수와 원본·출력 체크섬을 확인할 수 있습니다. [영상 검증 목록](provenance.json)

### 새 서버에서 복원

저장소 루트에서 `python3 scripts/render_pilot45.py`를 실행합니다. FFmpeg와 ffprobe, 비공개 백업 읽기 권한을 가진 `hf auth login`이 필요합니다. `--demo 25`로 한 회차만 복원할 수 있습니다. 1–32는 고정 리비전의 공개 카메라 프레임 아카이브 SHA-256과 연속 번호를 확인합니다. 35–45는 저장소의 공개 20 Hz 영상 체크섬을 검증합니다. 두 출력 형식 모두 해상도, 프레임 수와 시간을 검사한 뒤 `output/pilot45-media/`에 게시합니다. 인증정보나 캡처 원본을 웹 디렉터리에 두지 않습니다. [35–45 영상 출처](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/gallery/20261127-demo37-45-videos/provenance.json)

## Results and analysis

### 시연 계보와 결과

| 회차 | 관찰된 결과 | 새 시연에서 비교할 항목 |
| --- | --- | --- |
| 1–6 | 1은 픽업 5점. 2는 첫 소매, 반대 어깨, 왼쪽 위팔을 포함해 20점. 마지막에는 위팔 덮임을 잃었고 두 번째 소매와 목 통과는 0점. 3–6은 양팔 앞에 천이 와도 손끝 또는 소매가 가려졌습니다. | 한 팔의 소매 통과와 두 팔의 외형상 덮임을 구별하고 마지막까지 유지한 쪽을 기록합니다. |
| 7–13 | 7에서 가까운 손목이 두 노란 경계 사이에 보였습니다. 9의 419전이에서 여러 방법을 분기했습니다. 13의 496전이에서는 다시 잡은 끝이 집게와 함께 움직였습니다. | 턱 닫기 후 같은 천의 따라옴을 확인합니다. |
| 14–20 | 14–19에서 지지하는 쪽과 접근 방향을 바꿨습니다. 20은 4,440전이에서 픽업 5점. 3,109–3,407전이에 양팔 끝을 추적했으나 후반에 R0 재파지가 반복됐습니다. | 천과 손 사이의 변화가 없는 동작을 누적하지 않도록 손목·재파지 정체를 분리합니다. |
| 21–25 | 시연 20의 1,300전이에서 갈라진 계열입니다. 24의 왼팔 우선 시도는 전진이 불확실했고, 25에서 지지를 둔 바깥 접힘 재파지 후 왼쪽 가장자리가 팔 굽힘까지 가까워졌습니다. | 팔꿈치에 가장 가까워진 구간을 양쪽 각각 비교합니다. |
| 26–32 | 26은 양끝을 들어 목 쪽으로 옮겼으나 목 통과가 가려졌습니다. 27은 파지 직전에 끝났습니다. 28의 종료점에서 29–32가 갈라졌고, 같은 방식의 31과 32도 각각 5·0점이었습니다. | 같은 전이에서 복원해도 파지와 높이를 새로 판정합니다. |
| 33–38 | 33·34는 실행 계획만 확인했습니다. 35·36은 각각 바깥 밑단과 소매 인근 천을 시험해 0점. 37·38은 각각 0점과 픽업 5점이었으며 소매 출구가 가려졌습니다. | 노란 몸통 밑단을 소매 끝으로 세지 않고 줄무늬 전완과 실제 출구를 함께 추적합니다. |
| 39–45 | 39는 163전이에 중단. 40→43·44는 재파지 분기, 42→45는 손목 노출 분기입니다. 44의 첫 파지는 약 30 mm 올라간 뒤 후퇴 중 빠졌고, 세 번째 파지는 종료까지 유지됐습니다. 45의 60전이에 손목과 손 일부가 보였으나 소매 통과는 미확인. 44·45는 모두 0점입니다. | 짧은 상승, 정착, 실제로 사용할 후퇴 방향을 나누어 유지 여부를 검사합니다. |

[1–20 분석](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/active/20261125-demo1-20-analysis.ko.md) · [19–23 마감](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/active/20261126-demo19-23-closeout.ko.md) · [24–25 마감](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/active/20261126-demo24-25-closeout.ko.md) · [26–32 검증](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/active/20261126-demo26-32-handoff.ko.md) · [33–45 계보·종료 슬롯](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/gallery/README.md#시연-분석)

### 속도와 실패의 비용

시연 20의 실제 7시간 9분 중 모델 호출 대기가 약 76%, 시뮬레이터 호출이 약 18%였습니다. 양쪽 지지와 경로가 확인된 동작은 12–20전이를 묶고, 새 파지·가림·미끄러짐은 짧게 관찰하는 것이 비교할 수 있는 최적화입니다. 시연 44·45를 함께 실행한 구간의 총 처리량은 당시 L40S에서 분당 16.9전이였습니다. 새 서버의 실제 처리량과 착의까지 걸린 시간은 따로 측정해야 합니다. [시연 20 시간 기록](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/active/20261125-demo1-20-analysis.ko.md) · [동시 실행 측정](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/active/20261126-demo28-concurrency.ko.md)

### 연구를 적용할 순서

1. **수집 절차 수정.** 같은 실패에서 한 번에 한 가지 접근면이나 지지 방법을 바꾸고, 새 행동으로 회복되는지 확인합니다. SenseNova의 연구진 블로그와 HiPhys 기술 보고서는 절차 수정, 재수집, 정책 갱신을 구분해 비교하는 참고 사례입니다. [SenseNova-RoboRSI](https://huggingface.co/blog/sensenova/roborsi) · [HiPhys-RSI](https://behavior1k-champion.com/assets/HiPhys-RSI_tech_report.pdf)
2. **행동 복제와 중간 상태 초기화.** 승인한 파지·회복 구간만 BC에 포함하고, 복원·정착한 실제 카메라 자세를 확인합니다. 시연 25의 종료와 26의 2,346전이는 앞 행동이 같았지만 R0·R1 높이가 각각 19.6·13.8 cm 달랐습니다. 중간 초기화에서의 성공과 새로운 시작 배치에서의 성공을 따로 집계합니다. [DeepMimic](https://arxiv.org/abs/1804.02717) · [OpenPI](https://github.com/Physical-Intelligence/openpi) · [데이터 품질 연구](https://proceedings.mlr.press/v164/mandlekar22a.html)
3. **잔차 RL과 교정 데이터.** 반복되는 실패 상태에서 BC를 고정하고 작은 행동 보정을 학습하는 것은 후속 실험입니다. 먼저 여러 독립 시드에서 기준 성공률을 재고, 같은 조건에서 보정을 더한 정책과 비교합니다. 공개 영상 수집만으로 RL 성능을 보고할 수 없습니다. [Residual RL](https://arxiv.org/abs/1812.03201) · [DAgger](https://proceedings.mlr.press/v15/ross11a.html) · [착의 정책 연구 전체](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/active/20261126-dressing-policy-research.ko.md)

### 이전 실험과 착의 연구

11월 19일까지의 E00–E36 계열은 팀이 손목 걸침·지지·실패 복구를 조사한 별도 실험입니다. 이후 시연 1–45는 11월 22일부터 기록한 번호 체계를 사용합니다. 원본 run ID, 부모, 당시 프롬프트와 영상을 함께 찾아야 두 계열의 같은 숫자를 혼동하지 않습니다. [과거 결과 요약](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/HISTORY_SUMMARY.ko.md) · [E00–E36 원본 색인](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/EPISODES.md) · [E36 통합 보고서·연구 출처](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/tree/main/docs/reports/20261114-e36-integrated-review) · [주최 측 착의 영상의 전체 동작 분석](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/collection/research/2026-11-19-official-demo-full-review.ko.md)

실제 로봇으로 병원 가운을 입힌 Deep Haptic MPC 연구는 짧은 예측 범위에서 주먹과 팔꿈치에 소매가 더 자주 걸리는 현상을 보고했습니다. Force-Modulated Visual Policy 연구는 가려진 팔과 움직이는 팔에 대응하려고 시각 관측과 힘 센싱을 결합했습니다. 이번 시뮬레이션에서는 허용된 RGB-D와 로봇 상태로 손끝을 재관측하고, 당긴 후 한 구간 뒤에도 천이 제자리에 남는지 확인하는 실험으로 연결합니다. 실제 로봇의 힘 값을 착의 판정에 사용하지 않습니다. [Deep Haptic MPC 연구진 자료](https://sites.gatech.edu/hrl/haptic-mpc/) · [Force-Modulated Visual Policy 연구진 자료](https://dressing-motion.github.io/)

### 50점 판정

픽업·첫 소매·반대 어깨·둘째 소매·왼쪽 및 오른쪽 위팔이 각 5점, 목 통과와 앞면 방향이 각 10점입니다. 양팔을 지나 목을 통과시킨 뒤 어깨 안착과 앞면 방향을 확인합니다. 로컬 원점수와 최종 자세의 지속 여부, 착의 성공 플래그를 별도로 남깁니다. [공식 대회](https://emprise.cs.cornell.edu/phyrc/challenge-2027/) · [항목별 점수 기준](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/competition/EVALUATION.md) · [연구 문서 전체 목차](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/main/docs/ARCHIVE.md)
