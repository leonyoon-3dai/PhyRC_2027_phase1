# PhyRC 2027 · 두 로봇의 티셔츠 착의

두 대의 Stretch 4가 테이블에서 티셔츠를 집어 앉아 있는 마네킹에게 입힙니다. 사람과 AI가 조작한 시연으로 학습하고, 같은 출발 장면에서 두 로봇의 움직임을 비교합니다. [대회 안내](https://emprise.cs.cornell.edu/phyrc/challenge-2027/) · [연구 문서](docs/README.md)

<a id="next-ultra-experiment"></a>

## Initial Experiment · 옷 찾기부터 양팔 착의까지

π0.5 · SmolVLA · GPT‑6.2 Astra Ultra가 다섯 과제를 각각 60초간 수행합니다. 기존 시연으로 먼저 비교하고, 실패를 보완한 시연을 더해 다시 평가합니다.

[![초기 실험의 계획·영상·결과 열기](docs/assets/initial-experiment.svg)](docs/initial-experiment/README.md)

<a id="73-second-table-pickup-pilot"></a>

## 73초 테이블 파지 파일럿

| π0.5의 테이블 접근 | SmolVLA의 손목 시야 |
| --- | --- |
| [![π0.5 실제 5개 카메라 영상 재생](docs/table-pickup-pilot/media/C-five-cameras.jpg)](docs/table-pickup-pilot/media/C-five-cameras.mp4) | [![SmolVLA 실제 5개 카메라 영상 재생](docs/table-pickup-pilot/media/D-five-cameras.jpg)](docs/table-pickup-pilot/media/D-five-cameras.mp4) |

[시드 42의 네 정책 · 파지 기록과 학습 곡선 보기 →](docs/table-pickup-pilot/README.md)

<a id="dressing-atlas-collection"></a>
<a id="atlas-control-room"></a>

## 시연을 어떻게 모았나

| 사람이 직접 조작한 첫 시연 | Episode Studio에서 수집한 옷단 정렬과 들기 |
| --- | --- |
| [![사람이 테이블에서 옷을 집어 운반하는 영상](docs/project/assets/20261026-human-demo-preview.gif)](docs/videos/20261026-human-pickup-transport.mp4) | [![Studio의 셔츠 접근과 집게 정렬 영상](docs/table-pickup-pilot/media/data-studio-stages.jpg)](docs/table-pickup-pilot/media/data-studio-lift.mp4) |

사람의 원격 조작에서 시작해 Atlas에서 GPT 조작과 복구를 수집했고, Studio에서는 현행 마찰 조건으로 독립 시연 6건을 기록했습니다. [수집 과정과 대표 영상](docs/README.md#collection) · [조작 방식별 데이터](docs/first-submission/data.ko.md)

[첫 모델과 제출 기록](docs/first-submission/README.md) · [공식 채점 기준](docs/competition/EVALUATION.md) · [날짜별 보관함](docs/ARCHIVE.md)
