# 12월 10일 초기 실험 복원 기록

> **V8 이후 복원은 [12월 14일 클린 서버 인계서](score-first.ko.md)를 사용합니다.** 이 문서는 이전 A/B 대기열을 재현할 때만 참고합니다. 아래의 `launch`와 예약 명령은 현재 재개 절차에서 제외합니다.

[실험 현황](README.md) / [학습 조건과 고정 시드](training.ko.md)

<a id="handoff-1210"></a>

## 12월 10일 인계 · 개발 뒤집기 평가까지

| 구분 | 인계 시점 | 다음 클린 서버 |
| --- | --- | --- |
| A 데이터 | 기존 시연 10개의 학습 전이 6,658개, 별도 검증 전이 2,000개. 선별 목록과 변환한 HDF5 보존 | `cache-A/manifest.json`과 캐시를 복원해 같은 분할 사용. [데이터 구성](training.ko.md) |
| A 학습 | π0.5·SmolVLA 완료. 검증 오차로 선택한 9,600·1,600번째 가중치 보존 | 두 평가용 ZIP을 복원해 재사용 |
| 개발 평가 | Astra·SmolVLA의 접근(T1), 양쪽 파지(T2), 뒤집기(T3) 각 1회. 총 **6/9** | π0.5 T1(시드 42) → T2·T3(시드 18207) |
| 정식 A | **0/30**. T1·T2·T3은 두 보류 시드의 시작 자세가 검증돼 **18건** 실행 가능 | Astra 대기열은 T1 시드 80131, 92821 순서로 시작. VLA는 개발 평가 후 진행 |
| 손목·팔꿈치 착의 | 손목 착의(T5) 직전 자세는 두 시드 모두 한쪽 지지를 얻었으나 V넥 하향 1초 유지에 실패. T5·T6의 **12건** 대기 | 개발 시드에서 뒤집기 준비 동작을 개선하고 고정 보류 시드에서 독립 검증. T6은 두 손목이 소매에 들어간 상태에서 시작 |
| 증강 B | 생성·재학습 대기, 정식 **0/30** | A 정식 평가와 독립 판독 완료 → 개발 실패 분석 → 훈련 전용 교정 시연 수집·검수 → B 재학습·같은 30건 평가 |

최종 두 T3는 같은 시작 자세와 시드 18207에서 각각 60초를 완주했고 공식 점수는 모두 5/50이었다. Astra는 한 집게로 옷을 돌렸지만 목선이 접혀 V넥 방향을 판독할 수 없었다. SmolVLA는 마지막에도 두 집게가 옷을 잡고 있어 한쪽 파지·뒤집기 기준에서 실패했다. 실험 페이지에서 개발 영상 6개를 바로 재생할 수 있다. 각 플레이어가 내려주는 MP4의 SHA-256을 원본과 대조했다. [조작 영상·물리 측정·독립 판독](README.md#새-실험-결과)

기존 호스트의 실험 예약은 해제했다. 서버 반납은 사용자 리뷰 뒤 직접 진행하며, 새 호스트에서 복구 자료를 확인한 뒤 `clean_host launch`를 실행해야 실험이 시작된다. [정식 A/B 원장](round-status.json)

| 고정 복원 지점 | 값 |
| --- | --- |
| 스냅샷 | [20261210-A-dev-T3-handoff · 비공개 매니페스트](https://huggingface.co/datasets/leonayoon/phyrc-2027-phase1-private-backup/blob/2108f91f24125861514c438a8991436c801d6773/continuity/v1/snapshots/20261210-A-dev-T3-handoff.json) |
| 원격 리비전 | `2108f91f24125861514c438a8991436c801d6773` |
| 매니페스트 SHA-256 | `d3fcde7818ab74418aa058904269e933fd1e7122c5dc919d483282f6ccabd176` |
| 크기 | 48,635,152,304바이트(48.64 GB). 보관 파일 147개에 평가·운영 원장을 담은 아카이브가 포함된다. |

**15:53 KST 최종 검증 완료.** 이 리비전에서 원격 객체 88개 전체를 현재 서버의 빈 경로에 다시 내려받아 SHA-256을 확인했다. 복원된 두 T3의 행동 각 1,200개·물리 표본 1,201개·카메라 시점 301개를 다시 읽었고, 측정값·영상·독립 판독이 마감 원장과 일치했다. 복원한 대기열의 모의 실행에서 다음 배정은 π0.5 개발 T1(42)과 Astra 정식 T1(80131)이었다. 검증은 CPU에서 마쳤으며 새 GPU에서의 첫 60초 시뮬레이션은 재개할 때 확인한다. 복원본의 `phyrc-initial/continuity-runtime/dec10-drain/verify-readme.md`에 같은 검증을 다시 실행하는 명령이 있다.

다음 클린 서버에서 에이전트에게 전달할 문장

> 이 저장소의 12월 10일 T3 인계 스냅샷을 고정 리비전으로 복원하고, 개발 평가 6/9와 정식 A·B 각 0/30을 확인한 뒤 L40 한 장에서 남은 A 실험을 재개해 주세요. A 완료·실패 분석 후에 B 증강으로 넘어갑니다.

### 이전 복원 점검

[비공개 백업 최신 포인터](https://huggingface.co/datasets/leonayoon/phyrc-2027-phase1-private-backup/blob/main/continuity/v1/latest.json)

| 12월 10일 복구 점검 (KST) | 실제 확인한 내용 |
| --- | --- |
| 14:31 스냅샷 · 전체 복원 | 14:55 현재 서버의 빈 경로에 원격 객체 84개(42.99 GB)를 모두 내려받아 파일 142개의 SHA-256을 확인했다. [고정 스냅샷](https://huggingface.co/datasets/leonayoon/phyrc-2027-phase1-private-backup/blob/849a2432ca50aa847671ec441ea5b3c62ee04711/continuity/v1/snapshots/20261210T0531Z.json) |
| 14:50 스냅샷 · A 학습 완료 | 최종 π0.5(5.45 GB)와 SmolVLA(1.20 GB) 평가용 번들을 포함한다. 14:55에 추가된 객체 15개(5.65 GB)를 원격에서 다시 읽어 해시를 검증했다. 이 시점부터 A 평가에 두 번들을 바로 쓸 수 있다. [고정 스냅샷](https://huggingface.co/datasets/leonayoon/phyrc-2027-phase1-private-backup/blob/eb596b6341c49e38ee6db5fc236ea03ddf16343b/continuity/v1/snapshots/20261210T055045Z.json) |

14:31 복원본에서 Docker 이미지 ID 3개와 이미지 구성 파일·레이어 68개의 해시를 대조했다. 공식 CP3 커밋의 코드를 사용해 개발 T1 기록을 다시 읽었을 때 Astra와 SmolVLA 모두 60초·카메라 시점 301개였고, 기록된 공식 점수는 각각 5점·0점이었다. 이 점검은 같은 서버의 CPU에서 진행했다. 새 GPU 호스트의 시뮬레이션 완주는 서버를 이전할 때 확인한다.

## 서버를 반납하기 전

저장소 루트에서 실행한다. 백업하는 동안에도 학습과 시뮬레이션은 계속 진행할 수 있다. 다음 서버에는 최신 백업의 **스냅샷 ID와 검증된 원격 리비전**을 함께 전달한다.

```bash
.venv/bin/python -m participant.initial_experiment.continuity_snapshot backup
.venv/bin/python -m participant.initial_experiment.continuity_snapshot verify
```

같은 날 검증된 백업이 여럿이면 원하는 시점의 `--snapshot ID --revision SHA`를 지정한다. 시작 시각 이후 완료된 작업까지 가져가려면 마지막 백업을 한 번 더 실행한다. 다음 서버에서 대기열을 재개하면 한국시간 12월 16일까지 매시 21분 백업과 5분 간격의 새 정책 ZIP 점검이 다시 예약된다. 서버 반납 전에는 지정한 스냅샷의 **원격 무결성 검증 완료**를 확인한다. [백업 타이머](../../participant/initial_experiment/backup_timer.sh) · [스냅샷·검증 코드](../../participant/initial_experiment/continuity_snapshot.py)

| 상태 | 새 서버에서 이어지는 지점 |
| --- | --- |
| π0.5 | 12월 10일 복구 사례에서는 11,050번째 업데이트까지 로그가 있었고, 가중치·옵티마이저가 함께 남은 경계는 9,600이었다. 9,601부터 같은 학습 행을 사용한다. 백업 시점에 학습·번들이 완료됐으면 그 번들을 사용한다. |
| SmolVLA | 학습 원장·선택한 가중치·정규화·정책 ZIP을 복원한다. B에서 중간에 멈춘 학습은 보존된 폴더를 별도 보관하고, 동일한 훈련 자료와 고정 시드로 해당 모델의 B 학습을 다시 실행한다. 현재 B 대기열에는 옵티마이저 중간 재개 기능이 없다. |
| 완료된 평가와 영상 판독 | 조건·시드·정량 파일과 독립 판독 영수증을 유지한다. 공식 점수가 0인 정상 완료 시행도 완료 상태로 남는다. |
| 실행 중이던 60초 시행 | 백업 시각의 마지막 카메라 경계와 부분 기록을 보존한다. 검증된 접두 행동으로 같은 출발 자세를 재생하고 새 실행 ID로 60초를 다시 시작한다. |
| 뒤집기·착의 시작 자세 | 공식 CP3 커밋, 시드, 행동 파일 해시와 독립 재생 영수증을 확인한다. 검증 전 후보의 물리 재생과 영상 판독은 다시 진행한다. |

## 파일만 복구해 볼 때

새 호스트는 Docker와 NVIDIA Container Toolkit을 사용할 수 있는 Linux 서버를 기준으로 한다. **파일 검증과 모의 복원에는 GPU가 필요하지 않다.** 아래는 동일 사용자의 예다. 비공개 Hugging Face 데이터셋을 읽을 권한이 있는 계정으로 서버에서 로그인한다.

```bash
git clone https://github.com/leonyoon-3dai/PhyRC_2027_phase1.git /home/shadeform/PhyRC_2027_phase1
cd /home/shadeform/PhyRC_2027_phase1
uv venv --python 3.12.16 .venv
uv pip install --python .venv/bin/python 'huggingface-hub==2.5.0'
.venv/bin/hf auth login
.venv/bin/python -m participant.initial_experiment.continuity_snapshot restore \
  --snapshot 20261210-A-dev-T3-handoff --revision 2108f91f24125861514c438a8991436c801d6773 \
  --dest /var/tmp/phyrc-rehearsal --work /var/tmp/phyrc-restore-work
.venv/bin/python -m participant.initial_experiment.clean_host status --data-root /var/tmp/phyrc-rehearsal
```

`--dest`는 복구 전용 빈 경로로 지정한다. `runtime/state.json`에서 원본 커밋, 세 실행 환경의 이미지 ID, 시행별 보존 경계와 원장 시각을 확인한다. 정책 ZIP은 각 멤버 해시를 검사하며 복원한다. 재개 시점의 체크포인트와 학습 행 출처는 `model-state.json`에 있다. [모델 보존·복원 코드](../../participant/initial_experiment/freeze_model.py)

## 실제 GPU 서버에서 재개할 때

이전 서버를 정리하거나 작업을 중지해 **한 서버가 실험을 수행하도록** 한다. 기존 검증 영수증에는 절대 경로가 기록되어 있어 사용자 작업 트리는 `/home/shadeform/PhyRC_2027_phase1`, 실험 데이터는 `/data`에 둔다. 일정은 한국시간 기준이며 예약 시각은 새 호스트의 시간대로 변환한다. 공개 자료 갱신과 조작 에이전트를 사용하려면 새 호스트에서 기존에 허용된 GitHub 계정과 Codex 계정으로 로그인한다. 자격 증명은 호스트에서 준비한다.

1. **고정 시점 다운로드.** 위 예제의 저장소 복제·Python 환경 생성·Hugging Face 로그인까지 준비한 뒤 아래 블록을 실행한다. 새 서버의 비어 있는 `/data`에 복원하며, 파일 확인만 하는 모의 복원은 생략할 수 있다. 임시 작업 경로와 충분한 디스크 공간을 확보한다. Docker 이미지 압축 파일, 압축 해제 후 레이어, 체크포인트·기본 가중치와 Python 환경이 함께 놓인다.
2. **실행 환경 준비.** 프로젝트 소스는 스냅샷에 기록된 커밋과 당시의 실행기 세 파일을 사용한다. 준비 스크립트는 해당 Git 커밋에서 정책·채점·시뮬레이션 코드의 차이만 읽어 적용하고, 허용된 세 실행 파일에는 비공개 스냅샷의 내용을 입힌다. 새 서버의 main과 복구 도구를 유지하며, 연구 소스·복구 도구 각각의 커밋과 적용한 파일의 SHA-256을 `phyrc-initial/continuity-runtime/project-source.json`에 남긴다.
3. **검증과 시작.** 환경 준비 스크립트가 공식 CP3 세 checkout, Docker 이미지, Python 런타임 및 조작 모델 CLI를 준비한다. `preflight`는 이미지 ID·CUDA 장치·공식 커밋·출발 자세 영수증을 확인한다. `launch`가 이전 서버의 미완료 기록을 보존하고 독립 tmux 대기열을 시작한다.

```bash
cd /home/shadeform/PhyRC_2027_phase1
.venv/bin/python -m participant.initial_experiment.continuity_snapshot restore \
  --snapshot 20261210-A-dev-T3-handoff --revision 2108f91f24125861514c438a8991436c801d6773 \
  --dest /data --work /var/tmp/phyrc-restore-work
.venv/bin/python -m participant.initial_experiment.clean_host status --data-root /data
bash participant/initial_experiment/restore_runtime.sh
/data/phyrc-initial/actor/node_modules/.bin/codex login
gh auth login
gh auth setup-git
.venv/bin/python -m participant.initial_experiment.clean_host preflight
.venv/bin/python -m participant.initial_experiment.clean_host launch
.venv/bin/python -m participant.initial_experiment.clean_host status
tmux ls
```

이전 호스트의 PID와 잠금 파일은 새 프로세스를 식별하는 데 사용하지 않는다. 새 서버에서 `launch`를 다시 호출하면 이미 실행 중인 동일 작업 세션은 유지된다. 복구 전에 중단된 작업의 대기열 기록은 `/data/phyrc-initial/restored-interruptions/`, 새 시작 로그는 `/data/phyrc-initial/clean-host-workers/`에서 확인한다. 새 CPU·GPU에서 처음 실행한 학습 스텝과 첫 60초 평가가 완주한 시각은 운영 원장에 별도 기록한다. [준비·대기열 재개 코드](../../participant/initial_experiment/clean_host.py)

### 실행 환경의 재현 기준

| 구성 | 복원 방법 |
| --- | --- |
| Isaac Sim과 두 VLA 정책 런타임 | `/data/runtime/cp3-images.tar.zst`를 `zstd -dc … \| docker load`로 읽고 `runtime/images.json`의 세 이미지 ID와 대조한다. 공식 CP3 세 checkout은 동일 커밋 `2d949c3a`에서 `run.sh prepare`를 사용한다. |
| 학습·검수 환경 | OpenPI `215abfb2` / Python 3.11.18, 수집·검수·SmolVLA·가상 손목 위치 추정은 각각 Python 3.12.16 환경. 스냅샷의 `phyrc-initial/continuity-runtime/*.requirements.txt`가 사용한 버전을 기록한다. |
| GPT 조작과 독립 판독 | 보존한 npm lockfile로 `codex-cli 0.166.0`을 설치하고 평가 코드에 고정된 격리 컨테이너 이미지를 내려받는다. 정책 입력·판독 관측·시드 계보는 평가 시점의 규격을 따른다. |
| 보고 일정 | `launch`가 기존 crontab에 해당 작업만 추가한다. 12월 10일 23:05 KST 점검, 11–16일 09:00 KST 후속 연구, 매시 21분 백업. 자동 백업만 복원하려면 `bash participant/initial_experiment/backup_timer.sh install`을 사용한다. |

[공식 호스트 설치 절차](../competition/SETUP.md) · [고정 의존성 설치 코드](../../participant/initial_experiment/restore_runtime.sh) · [초기 실험 평가 진행 원장](round-status.json)
