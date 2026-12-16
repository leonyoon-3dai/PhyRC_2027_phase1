# PhyRC 2027 · 두 로봇의 티셔츠 착의

**[▶ 시연 영상 갤러리 · 73개](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/latest.html)**　·　**[▶ 정책 실험 영상 갤러리 · 113개](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/policy.html)**

**[S02 최종 제출과 실험 요약](docs/initial-experiment/final.ko.md)**　·　[실행별 기록](docs/initial-experiment/score-first-log.ko.md)　·　[S02 개발 영상](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/policy.html#s02-18207)

2026년 12월 16일 실험을 종료했다. 최종 제출은 **S02 · 접수 1115746**이다. 개발 배치 18207에서 파지 5점을 얻고 왼손 재진입을 확인했다. 소매 통과에 따른 추가 득점은 없었다. 대회 최종 점수는 이 기록에 포함하지 않았다.

두 갤러리는 실험 서버가 종료된 뒤에도 공개 저장소의 고정 버전에서 재생된다. 첫 화면에 외부 콘텐츠 안내가 뜨면 **Open the page**를 선택한다.

<a id="plan"></a>

## V9에서 시험한 순서

| 단계 | 할 일 | 영상에서 확인할 장면 |
|---|---|---|
| 01 | V넥을 아래로 정렬 | 길게 늘어진 노란 밑단 두 줄 사이의 공간 |
| 02 | 첫 손목에 끼우기 | 손끝부터 손목까지 두 줄 사이로 진입 |
| 03 | 반대 손목에 끼우기 | 먼저 걸친 손목을 유지하며 반대 손 진입 |
| 04 | 양쪽을 조금씩 당기기 | 장력을 풀어도 양쪽 동시 유지 0.5초 이상 |

- **[V6 · 33–37초](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html#v6-18207)**　노란 밑단 두 줄이 함께 손목 위를 지나감 → 진입 실패
- **[V8](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html#v8-18207)**　양손이 천에 가려짐 → 판정 보류
- **[이후 단계](docs/initial-experiment/v9.ko.md#roadmap)**　팔꿈치 → 양손 소매 통과 → 머리와 목 → 로컬 정책 학습

<a id="restart"></a>

## 기록 열람과 복원

두 서버의 시연과 자동 실행을 종료했다. 보존한 자료를 먼저 확인하고 새 실행이나 제출은 별도 결정이 있을 때만 진행한다. 복원 문서의 V9 작업 지시는 당시의 실험 절차다.

[설치·로그인·복제](docs/codex-install.md)　·　[복원·검증 명령](docs/initial-experiment/score-first.ko.md#restore)　·　[작업 지침](AGENTS.md)

<a id="videos"></a>
<a id="results"></a>
<a id="next-ultra-experiment"></a>
<a id="73-second-table-pickup-pilot"></a>
<a id="data"></a>
<a id="dressing-atlas-collection"></a>
<a id="atlas-control-room"></a>

## 영상과 기록

| 자료 | 바로가기 |
|---|---|
| 시연 | [최신순 재생](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html) · [CP3 영상 18건](docs/initial-experiment/cp3-dec14/README.md#all) · [사람과 GPT의 시연](docs/gallery/README.ko.md) |
| 실험 | [V1–V8 요약](docs/initial-experiment/from-demos-to-submission.ko.md) · [실행 원장](docs/initial-experiment/score-first-log.ko.md) · [첫 제출](docs/first-submission/results.ko.md#codabench-1095281) |
| 데이터 | [수집 방식](docs/collection/README.ko.md) · [선별·학습](docs/data-pipeline/README.md) · [학습·검증 분할](docs/first-submission/data.ko.md) |
| 개발 | [제어기](participant/score_first/) · [테스트](tests/) · [연구 문서](docs/README.md) · [보관 자료](docs/ARCHIVE.md) |

<a id="공식-착의-데모"></a>

<details>
<summary>공식 착의 시연과 50점 채점표</summary>

https://github.com/user-attachments/assets/bc0e85d1-e16e-48a9-892b-8e74f4c6172d

[![픽업 5점, 소매와 양팔 25점, 목과 앞면 20점](docs/assets/score-summary.ko.png)](docs/project/assets/score-roadmap-20261104/score-roadmap.ko.svg)

[대회 페이지](https://emprise.cs.cornell.edu/phyrc/challenge-2027/) · [공식 환경](docs/competition/SETUP.md) · [채점 기준](docs/competition/EVALUATION.md#score-items) · [정책 규칙](docs/competition/RULES.md)

</details>

[![Codex CLI 설치 명령 보기](docs/assets/codex-install-menu.svg)](docs/codex-install-npm.md)
