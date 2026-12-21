# PhyRC 2027 · 두 로봇의 티셔츠 착의

[![착의 RSI 실험 계획](neckline/plan.svg)](neckline/README.ko.md) [![착의 시연 갤러리](neckline/gallery.svg)](https://leonayoon-phyrc-2027-rsi.static.hf.space/)

**[모바일·PC 공개 갤러리](https://leonayoon-phyrc-2027-rsi.static.hf.space/)**　·　[GitHub 갤러리](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/neckline/site/index.html)

휴대폰과 PC에서 로그인이나 포트 전달 없이 볼 수 있다. 진행 단계와 수치는 약 30초마다 갱신된다. A/B 검증이 끝나면 시연 영상과 착의 점수를 공개한다. 실시간 카메라 미리보기와 모델 응답은 공개하지 않는다.

**[야간 RSI 실행 안내](neckline/README.ko.md#start)**　L40S 또는 L40 한 대에서 두 시연을 병렬 실행한다. GPT-6.3 Astra Max가 조작을 판단하고 Ultra가 다음 A/B 조건을 선택한다. 첫 소매 5점이 확인되면 성공 시점까지의 동작을 두 환경에서 재생한다. 반대 소매, 목, 어깨와 위팔, V넥 앞면 정렬까지 추가 득점을 이어간다.

```bash
bash neckline/start.sh overnight
```

Codex와 비공개 HF 보관함에 로그인한 서버에서 실행한다. 기본 한도는 준비 포함 8시간 또는 12쌍이다. 실시간 카메라 화면이 포함된 [서버 전용 갤러리](http://127.0.0.1:8770/)는 8770 포트를 비공개로 전달해 확인한다.

## Phase 1 보관 기록

**[▶ 시연 영상 갤러리 · 73개](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/latest.html)**　·　**[▶ 정책 실험 영상 갤러리 · 113개](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/policy.html)**

**[S02 최종 제출과 실험 요약](docs/initial-experiment/final.ko.md)**　·　[실행별 기록](docs/initial-experiment/score-first-log.ko.md)　·　[S02 개발 영상](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/policy.html#s02-18207)

2026년 12월 16일 대회 제출 실험을 종료했다. 최종 제출은 **S02 · 접수 1115746**이다. 개발 배치 18207에서 파지 5점을 얻고 왼손 재진입을 확인했다. 소매 통과에 따른 추가 득점은 없었다. 대회 최종 점수는 이 기록에 포함하지 않았다.

두 갤러리는 실험 서버가 종료된 뒤에도 공개 저장소의 고정 버전에서 재생된다. 첫 화면에 외부 콘텐츠 안내가 뜨면 **Open the page**를 선택한다.

## 새 서버에서 자료 확인

1. **코드·기록·영상**은 이 저장소와 위 두 갤러리에서 열 수 있다. 오프라인으로 보려면 아래 HF 보관함의 `cp3-gallery.zip`을 모두 풀고 `CP3/START.html`을 연다.
2. **원본 관측·행동 로그·학습 모델·제출본**은 권한이 있는 Hugging Face 계정으로 로그인한 뒤 [비공개 보관함](https://huggingface.co/datasets/leonayoon/phyrc-2027-phase1-private-backup/tree/main/preservation/20261216)과 [복원 안내](https://huggingface.co/datasets/leonayoon/phyrc-2027-phase1-private-backup/blob/main/preservation/20261216/README.md)를 연다. 접근 권한이 없으면 페이지가 보이지 않을 수 있다.
3. `catalog.csv`에서 영상 ID에 해당하는 스냅샷을 찾고 `snapshots.csv`에서 고정 버전을 확인한다. 복원 안내의 명령으로 필요한 항목부터 빈 폴더에 복원한다. 기본 복원 지점은 V8이며, 이후 기록은 각 스냅샷에 들어 있다.

영상 열람과 파일 복원에는 기존 실험 서버가 필요 없다. 시뮬레이션을 다시 실행하려면 GPU와 Isaac Sim 실행 환경을 별도로 준비해야 한다. 자료 확인 중에는 과거의 자동 실행 명령을 사용하지 않는다.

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
