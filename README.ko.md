# PhyRC 2027 · 두 로봇의 티셔츠 착의

## 73초 테이블 파지 파일럿

시드 42에서 두 로봇이 티셔츠를 찾아 함께 들어 올리는 과정을 비교했습니다. 선별한 시연 장면, CNN·π0.5·SmolVLA의 학습 곡선, 실제 평가 영상과 L40S 자원 사용량을 확인할 수 있습니다.

[![파일럿 보고서 열기](docs/assets/table-pickup-report.svg)](docs/table-pickup-pilot/README.md)

**[첫 제출 준비와 클린 GPU 실행](docs/first-submission/README.md)** · [조작 방식별 실험과 원본](docs/first-submission/data.ko.md) · [결과 확인](docs/first-submission/results.ko.md) · [후속 연구](docs/first-submission/research.ko.md)

**[연구계획서 PDF · 테이블 파지에서 양팔 소매 통과까지](docs/first-submission/dressing-policy-research.ko.pdf)**

마찰 0.5의 시연 6건, 27,633전이로 첫 BC를 학습·검증했습니다. 연구계획서는 현재 베이스라인, 여러 마찰 조건에서의 동작 구간 선별, 양팔 정책과 교정 학습을 비교합니다.

[![관제실](docs/assets/mobile-observatory-menu.svg)](docs/active/atlas-mobile.ko.md)

[Collection notes](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/#notes) · [Demo videos](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/#videos) · [Results and analysis](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/#results)

[Dressing Atlas 수집 기록과 관제실](README.md#dressing-atlas-collection) · [날짜별 실험과 시행착오](docs/ARCHIVE.md#chronology) · [12월 7일 최종 마감](docs/archive/atlas-collection-history.ko.md#2026년-12월-7일-복원-후-시연)

## 기존 시연 · PhyRC Dressing Pilot 45

초기 실험 1–45는 기존 번호와 재생·슬롯 계보를 유지합니다. 보존한 43개 시연의 40,191개 관측을 5분할 전체 GIF와 MP4로 재생할 수 있습니다. 시연 33·34는 계획만 확인됐고, 39는 중단된 163전이까지 담았습니다. [회차별 자료와 분석](docs/gallery/pilot45/README.ko.md) · [변환본 해시](docs/gallery/pilot45/provenance.json)

사용자가 선정한 기준은 양쪽 손목·팔꿈치를 잘 덮은 **시연 25**입니다. R0가 지지하는 동안 R1이 바깥 접힘을 다시 물고 짧게 들었을 때 같은 천이 따라왔습니다. 1,988–2,048전이에는 왼쪽 천 가장자리가 전완을 따라 이동했습니다. 당시 영상에서 양 손끝과 실제 소매 안쪽은 일부 가려졌고 로컬 원점수는 픽업 5/50이었습니다. [시연 25 전체 GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/?demo=25&format=gif#videos) · [구간별 증거와 평가](docs/active/20261126-demo25-27-analysis.ko.md)

## 첫 좌우 회차 기록 · PhyRC Dressing Atlas 1·2

두 시연은 초기 테이블에서 시작했습니다. 첫 좌우 쌍의 요청 시드는 43이며, 각각 별도 Isaac Sim과 GPT-6.2-Astra ultra 세션을 사용했습니다. 실행 ID는 데이터셋·회차·시도 번호로 구성됩니다. [당시 실행 계획과 판정 기준](docs/active/atlas-rapid-review.ko.md) · [비공개 데이터셋](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas)

| 화면 | 첫 계획 | 비교할 장면 |
| --- | --- | --- |
| 왼쪽 · 시연 1 | R0로 오른쪽을 받치고 R1이 왼손 근처 바깥 노란 밑단을 재파지 | 시험 상승과 정착 뒤에도 같은 접힘이 따라오는지, 반대쪽 지지를 유지하며 팔꿈치 쪽으로 옮길 수 있는지 확인 |
| 오른쪽 · 시연 2 | R1 지지를 유지하고 R0가 오른손 앞의 실제 소매 입구를 비스듬한 시점에서 정렬 | 손목·손끝과 같은 소매 테두리를 추적하고, 양쪽 손목을 확인한 뒤 번갈아 전진 |

- 파지·손끝 접촉이 불확실하면 2–5전이로 확인하고, 안정된 지지와 이동 경로가 보이면 12–20전이를 사용합니다. 같은 장애물에서 두 차례 관계가 바뀌지 않으면 접근 각도, 가장자리, 지지 장력, 베이스 위치 중 하나를 바꿉니다.
- 양 손목·양 팔꿈치의 덮임을 두 시점 이상에서 서로 다른 연속 두 결정에 걸쳐 확인하면 해당 단계의 시연을 마감합니다. 1·2에는 최고 단계가 20분간 전진하지 않고 진전 없는 결정이 4회 이상일 때 마감하는 초기 규칙을 적용했습니다. 당시 후속 회차에는 위의 단축 기준을 적용했습니다. 기술 중단·환경 종료도 사유와 시도 ID를 보존합니다.
- 정상 마감한 회차는 QC와 평가를 확인합니다. 성공한 방법을 유지하고 정체 뒤에는 반대편에서 성공한 방법이나 다음 후보를 시험합니다. 한 레인에서 정체가 3회 연속이면 상세 검토와 사용자 피드백을 기다립니다.
- 서로 다른 실제 초기 시드 3개에서 양팔 목표를 달성하고 리셋·QC·평가 유효성을 확인하면 이후 시연은 목과 양 어깨로 진행합니다. 가까운 테이블에서의 반복 재현과 공식 무작위 초기화 성능은 따로 평가합니다. 50점과 최종 착의 성공 여부도 별도로 기록합니다. [공식 배점](docs/competition/EVALUATION.md)
- 재귀적 개선은 시연에서 관찰한 실패와 성공을 다음 시도의 방법·프롬프트에 반영합니다. 정책 가중치 재학습, RSI 초기화 기반 잔차 RL과 독립 평가의 실험 설계는 연구 문서에 기록했습니다. [선행 연구와 실험 설계](docs/active/20261126-dressing-policy-research.ko.md)

실시간 화면에서 경과 시간, 전이 수, 처리 속도, 모델 응답 시간, GPU 사용량과 정체 여부를 확인합니다. 종료한 실행과 실패도 수집 이력에 남습니다. [백업·복원·재시작](docs/active/atlas-server.ko.md) · [관제실 운영](docs/active/atlas-observatory.ko.md)
