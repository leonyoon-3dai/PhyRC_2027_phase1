# PhyRC 2027 · 두 로봇의 티셔츠 착의

Cornell EmPRISE Lab과 KAIST RIRO Lab의 **Physical Robot Caregiving Challenge** 참가 연구입니다. Isaac Sim에서 두 대의 Stretch 4가 테이블 위 티셔츠를 들어, 앉아 있는 마네킹의 양손을 서로 다른 소매로 빼고 머리를 목선으로 통과시킵니다. 마지막에는 V넥 앞면이 앞을 향해야 합니다. [대회 안내](https://emprise.cs.cornell.edu/phyrc/challenge-2027/)

## Data Pipeline · 시연을 학습 데이터로

다섯 카메라와 두 로봇의 행동을 맞춰 기록하고, 옷단이 빠진 순간을 찾아 다음 교정 시연을 설계합니다. 수집 방법부터 물리·센서 검증, 데이터 증강 계획까지 실제 그림과 영상으로 볼 수 있습니다.

[![Data Pipeline · 수집에서 학습까지](docs/assets/data-pipeline.svg)](docs/data-pipeline/README.md)　[발표 구성과 그림](docs/data-pipeline/presentation.ko.md)

<a id="next-ultra-experiment"></a>

## Initial Experiment · 현재 실험

**π0.5 · SmolVLA · GPT‑6.2 Astra Ultra**가 옷 찾기부터 두 팔꿈치 착의까지 다섯 과제를 각각 60초간 수행합니다. 기존 시연과 실패 복구 시연을 추가한 조건을 같은 출발 자세에서 비교합니다.

12월 10일 인계 시점에는 Astra와 SmolVLA의 개발 평가 6건을 마쳤습니다. 아래에서 두 로봇의 조작 영상과 물리 측정값을 볼 수 있습니다. [클린 서버에서 이어갈 실험](docs/initial-experiment/clean-server.ko.md#handoff-1210)

[![초기 실험의 계획·영상·결과 열기](docs/assets/initial-experiment.svg)](docs/initial-experiment/README.md)

<a id="73-second-table-pickup-pilot"></a>

**이전 실험 · [73초 테이블 파지 파일럿 →](docs/table-pickup-pilot/README.md)**
두 로봇이 셔츠를 발견한 순간과 집게가 천을 실제로 붙잡았는지를 다섯 카메라와 물리 기록으로 대조했습니다.

<a id="공식-착의-데모"></a>

## 챌린지 · 어떻게 50점을 얻나

https://github.com/user-attachments/assets/bc0e85d1-e16e-48a9-892b-8e74f4c6172d

주최 측의 조작 시연 · 오버헤드 시점, 8배속. 아래 그림을 누르면 여덟 채점 항목을 자세히 볼 수 있습니다.

<a href="docs/project/assets/score-roadmap-20261104/score-roadmap.ko.svg">
  <picture>
    <source media="(max-width: 600px)" srcset="docs/assets/score-summary-mobile.ko.png">
    <img src="docs/assets/score-summary.ko.png" alt="옷 들어 올리기 5점, 소매·양팔 25점, 목과 앞면 20점">
  </picture>
</a>

점수는 달성한 항목마다 누적됩니다. **최종 착의 성공**은 서로 다른 소매로 나온 두 손, 목선을 통과한 머리, 올바른 앞면 방향을 동시에 0.5초 유지했을 때 확인합니다. [공식 판정 기준](docs/competition/EVALUATION.md#score-items)

<a id="dressing-atlas-collection"></a>
<a id="atlas-control-room"></a>

## 데이터 · 시연을 어떻게 모았나

| 사람 원격 조작 | GPT 조작 · Pilot과 Atlas | Episode Studio |
| --- | --- | --- |
| [![사람의 파지·운반 시연](docs/assets/home/human.jpg)](docs/collection/README.ko.md#human) | [![Pilot 2의 테이블 픽업](docs/assets/home/pilot.jpg)](docs/collection/README.ko.md#pilot) | [![두 손목 카메라로 옷단 정렬](docs/assets/home/studio.jpg)](docs/collection/README.ko.md#studio) |
| 사람이 카메라를 보며 두 로봇을 직접 조작했습니다. | AI의 파지·이탈·재시도를 같은 부모 시연과 연결했습니다. | 현행 마찰 조건에서 사람이 조작한 독립 시연 6건을 기록했습니다. |

시뮬레이션 0.05초마다 **로봇이 본 장면과 실행한 행동**을 짝지었습니다. [수집 영상과 원본 계보](docs/collection/README.ko.md) · [대표 시연 갤러리](docs/gallery/README.ko.md)

## 연구 방향 · 무엇을 개선하나

| 출발점 | 다음 비교 |
| --- | --- |
| [첫 모델과 대회 제출](docs/first-submission/README.md) | 사람 행동을 따라 하는 정책을 학습하고, 무작위 시작에서 공식 점수를 측정합니다. |
| [선별 시연과 실패 복구](docs/initial-experiment/plan.ko.md) | 접근·파지·뒤집기·손목·팔꿈치에서 막힌 곳을 찾아 Astra로 교정 시연을 만들고 세 모델을 재평가합니다. |

[연구 문서 목차](docs/README.md) · [연구계획서 PDF](docs/first-submission/dressing-policy-research.ko.pdf) · [공식 환경 설치](docs/competition/SETUP.md) · [실험 보관함](docs/ARCHIVE.md)
