# PhyRC 2027 · 두 로봇의 티셔츠 착의

## [시연에서 제출까지 · 두 로봇은 어떻게 셔츠를 움직였나](docs/initial-experiment/from-demos-to-submission.ko.md)

**12월 10~14일 한눈에 보기**　CNN·π0.5·SmolVLA의 파지 비교부터 교정 시연 A/B 계획, GPT‑6.3 Astra의 직접 조작, 현재의 로컬 RGB-D 제어까지 정리했습니다. 60초 실행을 세 카메라로 보면서 픽업 5점 뒤에 무엇이 막혔는지 확인할 수 있습니다.

[12단계 조작 영상](docs/initial-experiment/from-demos-to-submission.ko.md#motion)　·　[A/B와 모델별 결과](docs/initial-experiment/from-demos-to-submission.ko.md#history)　·　[Astra가 맡은 일](docs/initial-experiment/from-demos-to-submission.ko.md#astra)　·　[다음 실험](docs/initial-experiment/from-demos-to-submission.ko.md#next)　·　[제출 전 확인할 일](docs/initial-experiment/from-demos-to-submission.ko.md#submit)

Cornell EmPRISE Lab과 KAIST RIRO Lab의 **Physical Robot Caregiving Challenge** 참가 연구입니다. Isaac Sim에서 두 대의 Stretch 4가 테이블 위 티셔츠를 들어, 앉아 있는 마네킹의 양손을 서로 다른 소매로 빼고 머리를 목선으로 통과시킵니다. 마지막에는 V넥 앞면이 앞을 향해야 합니다. [대회 안내](https://emprise.cs.cornell.edu/phyrc/challenge-2027/)

## 12월 14일 · 픽업 5점 이후, 손목은 어디로 갔을까?

**[v6·v7 손목 영상 비교](docs/initial-experiment/from-demos-to-submission.ko.md#v6-v7)**　배치 18207에서 v6는 옆 이동을 빼고, v7은 정체 때 물러났다가 다시 당겼습니다. v6의 45초 화면에서 오른손이 보였지만 두 버전 모두 픽업 5점, 첫 소매 0점이었습니다.

**[07:09까지의 CP3 개발 실험 11건 · 사진과 영상](docs/initial-experiment/cp3-dec14/README.md)**　·　[두 영상 동시 재생 ↗](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/586cb9cdca5aca280f3f1aac511a90c7b50c0ca1/docs/initial-experiment/cp3-dec14/index.html#sleeves)　·　[전체 영상 목록](docs/initial-experiment/cp3-dec14/README.md#all)

RGB-D 제어기 v3는 세 개발 배치에서 모두 셔츠를 들어 올려 **5/50점**을 얻었습니다. 첫 소매 득점은 아직 없습니다. 아래 영상에서 왼쪽부터 v3, v4, v5가 옷단을 당길 때 줄무늬 팔과 파란 소매의 위치를 비교할 수 있습니다.

[![시드 42의 45~60초를 나란히 본 R1 머리 카메라 영상. 왼쪽부터 v3, v4, v5입니다.](docs/initial-experiment/cp3-dec14/media/sleeve-loop.webp)](docs/initial-experiment/cp3-dec14/README.md)

시드 42 · 45~60초 · 2배속 · 07:09 KST까지 완료한 개발 진단입니다. 동시 재생은 외부 미리보기에서 **Open the page**를 누르면 열립니다.

## 실험 환경과 재개 방법

**[클린 GPU 서버에서 시작하기](docs/initial-experiment/score-first.ko.md)**　[실험 6건 분석과 선택 근거](docs/initial-experiment/review-1213.ko.md)　[실행 기록과 현재 분기](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/cp3-score/docs/initial-experiment/score-first-log.ko.md)

클린 서버의 Codex에 보낼 한 줄

> https://github.com/leonyoon-3dai/PhyRC_2027_phase1 의 AGENTS.md와 클린 서버 시작 안내를 따라 CP3 실험을 첫 미완료 단계부터 진행하고, 제출 전 검증 결과까지 보고해 주세요. 업로드는 보류합니다.

## Data Pipeline · 시연을 학습 데이터로

다섯 카메라와 두 로봇의 행동을 맞춰 기록하고, 옷단이 빠진 순간을 찾아 다음 교정 시연을 설계합니다. 수집 방법부터 물리·센서 검증, 데이터 증강 계획까지 실제 그림과 영상으로 볼 수 있습니다.

[![Data Pipeline · 수집에서 학습까지](docs/assets/data-pipeline.svg)](docs/data-pipeline/README.md)　[발표 구성과 그림](docs/data-pipeline/presentation.ko.md)

<a id="next-ultra-experiment"></a>

## Initial Experiment · 초기 실험 기록

12월 10일 인계 시점에 SmolVLA와 π0.5의 학습을 마치고, GPT‑6.2 Astra Ultra와 SmolVLA가 접근, 양쪽 파지, 뒤집기를 각각 한 번 시도했습니다. **개발 평가 6/9건**을 마쳤고, 교정 시연을 추가하기 전후의 정식 비교는 아직 시작하지 않았습니다. [기존 실험 설계](docs/initial-experiment/plan.ko.md)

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

| 출발점 | 확인한 결과와 다음 단계 |
| --- | --- |
| [첫 모델과 대회 제출](docs/first-submission/README.md) | BC‑001의 로컬 평가와 Codabench 접수 기록을 확인합니다. |
| [파지와 소매 진입](docs/initial-experiment/review-1213.ko.md#strategy) | 기하 제어와 학습 정책을 같은 배치에서 비교하고, 확인된 실패 구간만 교정해 재평가합니다. |

[연구 문서 목차](docs/README.md) · [연구계획서 PDF](docs/first-submission/dressing-policy-research.ko.pdf) · [공식 환경 설치](docs/competition/SETUP.md) · [실험 보관함](docs/ARCHIVE.md)
