# PhyRC 2027 · 두 로봇이 티셔츠를 입히는 과정

Isaac Sim에서 두 대의 Stretch 4가 테이블 위 티셔츠를 집어 앉아 있는 마네킹에게 입힙니다. 두 손을 서로 다른 소매에 넣고 머리를 목선으로 통과시킨 뒤, V넥 앞면이 앞을 향하도록 맞추는 과제입니다. [Physical Robot Caregiving Challenge](https://emprise.cs.cornell.edu/phyrc/challenge-2027/)에 참가하며 모은 시연과 실험을 기록합니다.

[시연 수집](#data)　·　[실험 결과](#results)　·　[영상 갤러리](#videos)　·　[실패 분석과 다음 계획](#plan)　·　[클린 서버 재개](#restart)

**2026년 12월 14일 · V8까지 완료**　두 로봇이 셔츠를 들어 양손까지 옮겼습니다. V3·V4·V5는 세 배치에서 각각 한 번씩, V6·V7·V8은 배치 18207에서 한 번씩 시험했습니다. **12회 모두 픽업 5점, 첫 소매 0점**입니다. 대회 체크포인트 3(CP3)의 60초 로컬 개발 결과입니다.

[![V4가 셔츠를 찾고 양끝을 잡아 들어 올린 뒤 마네킹의 손 위로 옮기는 12단계 영상](docs/initial-experiment/media/v4-18207-motion.webp)](docs/initial-experiment/from-demos-to-submission.ko.md#motion)

*V4 · 배치 18207 · 시뮬레이션 60초를 4배속으로 재생합니다. 왼쪽부터 전체 화면, 두 로봇의 머리 카메라입니다.*

**[처음부터 읽기 → 시연에서 제출까지](docs/initial-experiment/from-demos-to-submission.ko.md)**　·　**[V6와 V8을 같은 시각에 비교하기 ↗](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#follow)**

<a id="data"></a>
<a id="dressing-atlas-collection"></a>
<a id="atlas-control-room"></a>

## 1. 시연을 어떻게 모았나

카메라 5대와 로봇 상태를 보고 두 로봇에 내린 명령을 0.05초 간격으로 짝지었습니다. 아래 사진을 누르면 각 방식의 시연 영상이 열립니다.

| 사람의 원격 조작 | GPT의 조작과 재시도 | Episode Studio |
| --- | --- | --- |
| [![사람이 지시한 파지와 운반](docs/assets/home/human.jpg)](docs/collection/README.ko.md#human) | [![Pilot 2에서 셔츠를 들어 올리는 장면](docs/assets/home/pilot.jpg)](docs/collection/README.ko.md#pilot) | [![손목 카메라로 옷단을 맞추는 장면](docs/assets/home/studio.jpg)](docs/collection/README.ko.md#studio) |
| 키보드로 옷단을 잡고 운반하며 필요한 동작을 확인했습니다. | Pilot과 Atlas에서 놓친 옷을 다시 집었습니다. Atlas 350회 중 292회가 기록 품질 검사를 통과했습니다. | 현재 마찰 조건에서 독립 시연 6건을 모았습니다. 총 27,633개 동작을 기록해 시연 5건으로 첫 모델을 학습하고 1건으로 검증했습니다. |

같은 자세에서 갈라진 재시도는 원본과 함께 관리합니다. 카메라와 행동이 온전히 기록됐는지, 실제로 옷을 입혔는지, 학습에 쓸 수 있는지는 따로 판정합니다.

[수집 방식과 계보](docs/collection/README.ko.md) · [데이터 선별과 학습 과정](docs/data-pipeline/README.md) · [학습·검증 분할](docs/first-submission/data.ko.md) · [선별 목록](docs/initial-experiment/selection.json)

<a id="results"></a>
<a id="next-ultra-experiment"></a>
<a id="73-second-table-pickup-pilot"></a>

## 2. 어떤 실험을 했고 무엇이 달라졌나

| 실험 | 관찰한 결과 | 다음에 확인한 질문 |
| --- | --- | --- |
| [첫 제출 BC‑001](docs/first-submission/results.ko.md#seed-42) | 사람의 행동을 모방한 모델은 900초 예산의 로컬 평가에서 천을 잡지 못해 0/50점을 받았습니다. | 접근과 파지 장면만 더 집중해서 학습하면 달라질까? |
| [같은 배치에서 73초 비교](docs/table-pickup-pilot/README.md) | CNN 두 종류와 영상·언어·행동 모델 π0.5, SmolVLA 모두 집게에 천이 붙지 않았습니다. | 테이블 찾기, 집기, 뒤집기를 나누면 어디서 막힐까? |
| [단계별 개발 진단](docs/initial-experiment/from-demos-to-submission.ko.md#history) | 파지 직전부터 시작하면 한쪽만 잡아도 5점을 얻었습니다. 교정 시연 추가 전후의 정식 A/B 비교는 보류했습니다. | 처음부터 두 집게로 안정적으로 옮길 수 있을까? |
| [색과 깊이로 직접 제어 · V1–V3](docs/initial-experiment/cp3-dec14/README.md) | 운반 경로를 바꾸고 회전할 때 집게가 모이는 양을 보정했습니다. V3는 세 배치 모두 5/50점입니다. | 마네킹의 손과 소매 입구를 어떻게 맞출까? |
| [당기는 경로와 재시도 · V4–V8](docs/initial-experiment/from-demos-to-submission.ko.md#v8) | 옆으로 이동하는 시점, 후퇴 후 재진입, 오른쪽 추가 당김을 바꿨습니다. 첫 소매 점수는 오르지 않았습니다. | 손이 천에 가려지기 전에 소매 입구를 확인할 수 있을까? |

현재 직접 제어기는 카메라의 색과 깊이(RGB-D)로 목표 위치를 계산하고 초당 20번 두 로봇의 움직임을 조정합니다. GPT‑6.3 Astra가 셔츠를 직접 돌린 [별도 진단](docs/initial-experiment/from-demos-to-submission.ko.md#astra)은 이미 양쪽을 잡은 자세에서 시작했습니다. 시작 조건과 시간이 달라 표의 점수만으로 모델 순위를 매길 수 없습니다.

<a id="videos"></a>

## 3. 영상 갤러리

| 보고 싶은 장면 | 영상에서 확인할 부분 |
| --- | --- |
| [사람과 GPT의 대표 시연](docs/gallery/README.ko.md) · [Pilot 1–45](docs/gallery/pilot45/README.ko.md) | 집게가 닫힌 뒤 천이 실제로 따라오는지 봅니다. |
| [12월 10일 모델별 영상 6건](docs/initial-experiment/README.md#새-실험-결과) | 처음부터 접근할 때와 이미 셔츠 앞에 있을 때의 차이를 봅니다. |
| [12월 14일 CP3 영상 18건과 측정값](docs/initial-experiment/cp3-dec14/README.md#all) | [운반 중 전도](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#route)와 [회전 전후의 집게 간격](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#turn)을 비교합니다. |
| [V3·V4·V5 동시 재생](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#triple) | 50–60초에 줄무늬 팔과 파란 소매 끝이 어긋나는 지점을 찾습니다. |
| [V6·V7 재진입](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#retry) · [V6·V8 추가 당김](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#follow) | 42–48초의 오른손과 노란 밑단을 살펴봅니다. [45초 정지 화면](docs/initial-experiment/media/v6-v8-45s.png) |

비교 화면은 외부 미리보기에서 **Open the page**를 누르면 열립니다. 좌우 방향키로 0.2초씩 이동할 수 있습니다. [MP4 파일 목록](docs/initial-experiment/cp3-dec14/README.md#all)에서도 각 영상을 내려받을 수 있습니다. [오프라인 비교 화면 만들기](docs/initial-experiment/cp3-dec14/README.md#offline)

<a id="plan"></a>

## 4. 손이 보이는데 왜 첫 소매는 0점일까?

[![배치 18207에서 위는 V6, 아래는 V8의 손목과 머리 카메라 비교](docs/initial-experiment/media/v6-v8-18207.webp)](docs/initial-experiment/from-demos-to-submission.ko.md#v8)

**위 V6 · 아래 V8**　같은 배치에서 각각 한 번씩 실행했습니다. V6의 45초 화면에 오른손이 보입니다. 첫 소매 5점을 얻으려면 손목과 손끝이 해당 소매 끝을 모두 통과해야 합니다. V8은 오른쪽을 두 번 더 당겼고, 46.15초부터 양손 통과를 확인하지 못해 남은 13.85초 동안 자세를 유지했습니다. 독립 영상 판독에서도 두 손목이 가려졌습니다.

1. **영상 검토**　40–42초에 두 실행에서 손끝과 밑단, 소매 끝이 어디에 있는지 비교합니다.
2. **다음 실험**　검토 의견을 반영해 바꿀 동작 하나를 정합니다. 목표는 픽업을 유지하면서 첫 소매까지 **10/50점**을 얻고 다른 개발 배치에서 재현하는 것입니다.
3. **후보 검증**　후보를 고정한 뒤 동일한 정책 ZIP으로 로드 검사와 900초 평가를 진행합니다. 새 후보의 평가와 대회 업로드는 아직 진행하지 않았습니다.

[실패 장면별 개선안](docs/initial-experiment/from-demos-to-submission.ko.md#next-trial) · [실행 시간과 점수 원장](docs/initial-experiment/score-first-log.ko.md#v8) · [첫 제출 접수 기록](docs/first-submission/results.ko.md#codabench-1095281) · [제출 전 검증](docs/initial-experiment/from-demos-to-submission.ko.md#submit)

<a id="공식-착의-데모"></a>

<details>
<summary><strong>주최 측의 완성 동작과 50점 채점표 보기</strong></summary>

https://github.com/user-attachments/assets/bc0e85d1-e16e-48a9-892b-8e74f4c6172d

주최 측 조작 시연 · 오버헤드 시점, 8배속입니다. 최종 성공은 양손이 서로 다른 소매로 나오고 머리가 목선을 통과하며 앞면이 올바른 상태를 동시에 0.5초 유지해야 합니다.

[![들기 5점, 소매와 양팔 25점, 목과 앞면 20점](docs/assets/score-summary.ko.png)](docs/project/assets/score-roadmap-20261104/score-roadmap.ko.svg)

[공식 채점 기준](docs/competition/EVALUATION.md#score-items) · [정책 입력과 규정](docs/competition/RULES.md)

</details>

## 5. 저장소 안내

| 경로 | 내용 |
| --- | --- |
| [연구 문서](docs/README.md) · [이전 기록](docs/ARCHIVE.md) | 시연, 학습, 평가, 시기별 보관 자료 |
| [현재 제어기](participant/score_first/) · [테스트](tests/) | 손 위치 추정, 파지와 운반, 후보 포장, 평가와 판독 |
| [초기 실험](participant/initial_experiment/) · [첫 제출](participant/first_submission/) | 학습·복원 도구, 모델 비교와 최초 제출 코드 |
| [공식 환경](docs/competition/SETUP.md) · [정책 인터페이스](config/policy_interface.json) | 시뮬레이터 설치 조건, 두 로봇의 관측과 행동 규격 |

<a id="restart"></a>

## 클린 서버에서 이어가기

**V8 실험과 독립 판독까지 마쳤습니다.** 공개 코드와 영상은 이 저장소의 `main`에, 원본 실행 기록과 모델은 [비공개 백업](docs/initial-experiment/score-first.ko.md#restore)에 보관합니다. 새 서버에서는 먼저 복원 상태를 검증합니다. 다음 실험은 영상 검토 의견을 받은 뒤 시작합니다.

[![Codex CLI 설치 명령 보기](docs/assets/codex-install-menu.svg)](docs/codex-install-npm.md)

[설치 · 로그인 · 실행 안내](docs/codex-install.md)　·　[클린 서버 인계서](docs/initial-experiment/score-first.ko.md)
