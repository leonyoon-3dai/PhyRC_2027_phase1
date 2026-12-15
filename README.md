# PhyRC 2027 · 두 로봇의 티셔츠 착의

**[▶ 최신 시연 보기](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html)**　·　**[클린 서버에서 V9 재개](docs/initial-experiment/score-first.ko.md)**　·　[전체 실험 계획](docs/initial-experiment/v9.ko.md#program)

- **목표**　Stretch 4 두 대로 마네킹의 양손을 한쪽씩 티셔츠 밑단에 넣고 두 손목에 걸친 상태를 유지한 채 팔꿈치까지 접근
- **최근 결과**　[V9.25 · 26385](docs/initial-experiment/score-first-log.ko.md#v9-25-26385) · 18207 양손목 지지 후 V10 시작 · 42 오른손 진입 미확인 · 26385 양손 진입 유력, 양손목 지지 미확인 · 5/50점
- **다음 실험**　[V9.26·27](docs/initial-experiment/v9.ko.md#pair150)에서 왼손과 오른손을 먼저 넣는 두 순서를 비교하고 두 번째 서버에서 [독립 실행 정책](docs/initial-experiment/v9.ko.md#offline-candidate) 시험

<a id="plan"></a>

## V9 진행 순서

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

## 클린 서버에서 Codex에 붙여넣기

```text
https://github.com/leonyoon-3dai/PhyRC_2027_phase1
AGENTS.md와 docs/initial-experiment/score-first.ko.md를 읽고 V9부터 재개해 주세요.
V8 백업 검증 후 원장에서 미실행인 다음 후보를 구현·테스트하고 개발 배치 18207에서 실행해 주세요.
V9.26·27은 0초에서 150초까지 한쪽씩 손목에 끼우고 양손목 지지를 확인하면 같은 시연에서 V10 팔꿈치 접근으로 이어가 주세요.
현재 서버에서 독립 시연 두 건을 병렬로 실행하고, 특별한 문제가 없고 처리량 이득이 있으면 사용자 피드백 전까지 계속 진행해 주세요.
매 시연 종료 후 영상과 기록을 갱신하고, 다음 조건을 스스로 선택해 판단 근거를 기록해 주세요.
기존 실험 중복 실행과 Codabench 제출은 제외합니다.
```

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
