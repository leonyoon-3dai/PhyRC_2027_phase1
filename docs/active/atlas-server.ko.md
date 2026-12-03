# Dressing Atlas 클린 서버 복원과 재개

Brev의 새 Ubuntu x86-64 GPU 서버에서 GitHub 저장소 주소를 Codex에 주고 **“Atlas 클린 서버 복원과 검증을 진행하고, 시연은 내 재개 요청을 기다려 주세요”**라고 요청할 수 있습니다. 아래 진입점은 현재 Git checkout의 수집 코드와 비공개 Hugging Face 데이터셋의 고정 revision을 조합합니다. 복원한 두 레인에는 시작 보류 표시가 생깁니다. [GitHub 저장소](https://github.com/leonyoon-3dai/PhyRC_2027_phase1) · [비공개 HF 데이터셋](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas)

## 12월 3일 마감 복원

최신 Git checkout에서 12월 3일 마감의 고정 비공개 백업을 복원합니다. 확인 대상은 `drained` 원장, 좌측 179번의 **사용자 지정 40전이 정기 슬롯과 실제 64전이 종료 슬롯**, 우측 182번의 **40전이 종료 슬롯**, 양쪽 HDF5와 `output/atlas/next-session.json`입니다. [12월 3일 마감과 서버 인계](20261203-atlas-review.ko.md) · [고정 비공개 백업](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/tree/90879cbdb6b8c568d7a67fc783fff3f12250ee5d)

```bash
python3 participant/ops/atlas_clean_server.py plan
python3 participant/ops/atlas_clean_server.py restore --data-only --revision 90879cbdb6b8c568d7a67fc783fff3f12250ee5d
python3 participant/ops/atlas_clean_server.py verify
```

HF에 로그인한 계정으로 데이터를 복원합니다. `verify`에서 종료 원장과 두 시연의 해시·전이 수를 확인합니다. 다음 시연 계획은 비워 두었으므로, 새 서버에서는 사용자가 시작점과 동작을 입력할 때까지 수집 대기 상태를 유지합니다. 실행 준비용 GPU와 터널을 나중에 구성할 때는 기존 비공개 Site에 새 원본을 연결합니다. 원장, 정기 슬롯, 백업은 Site와 독립적으로 복원할 수 있습니다. [관제실 재연결](atlas-observatory.ko.md#클린-서버와-https-연결) · [12월 2일 이전 마감 기록](20261202-atlas-review.ko.md)

### 12월 2일 마감 복원

12월 2일의 종료 시연과 당시 고정 revision은 별도 마감 기록에서 확인합니다. [12월 2일 기록](20261202-atlas-review.ko.md)

## 새 서버에서 실행

저장소 루트에서 `python3 participant/ops/atlas_clean_server.py login`을 실행하면 복원 전에 백업 서비스 계정의 Hugging Face 인증을 준비할 수 있습니다. 브라우저 인증을 선택하거나 터미널의 비공개 입력란에 토큰을 입력합니다. 완료 메시지는 서버에 저장된 인증으로 Atlas 비공개 데이터셋 쓰기 권한까지 확인했을 때 표시됩니다.

```bash
git clone --branch main https://github.com/leonyoon-3dai/PhyRC_2027_phase1.git
cd PhyRC_2027_phase1
python3 participant/ops/atlas_clean_server.py
python3 participant/ops/atlas_clean_server.py verify
```

기본 명령은 디렉터리에 캠페인이 없는지 확인하고, Python 3.12 가상환경과 Hugging Face CLI를 준비합니다. 복원·로그인·재개 모두 사용자 도구 디렉터리에 `hf`가 없으면 uv로 설치하고, 필요한 경우 새 터미널의 PATH를 설정합니다. 일반 터미널에서 `hf auth login --help`로 설치를 확인하고, 인증이 필요하면 `hf auth login`을 실행합니다. 현재 계정으로 비공개 데이터셋을 읽을 수 있으면 기존 인증을 재사용합니다. 터미널이 없는 작업에는 접근 가능한 `HF_TOKEN`을 호스트의 비밀 관리 기능으로 전달할 수 있습니다. 개인 토큰·Codex 로그인 파일·관제실 키는 호스트마다 따로 설정합니다.

Git 소스는 clone 시 checkout한 커밋을 유지합니다. 원래 물리 시뮬레이터·자산의 고정 버전은 저장소의 실행 잠금 파일을 따릅니다. HF `main`은 처음 한 번만 조회해 불변 SHA로 고정합니다. 이후 재실행은 같은 SHA에서 이어갑니다. 고정 revision을 직접 지정하려면 `--revision <40자리 SHA>`를 사용합니다. 데이터부터 확인할 CPU 서버와 GPU 준비를 미룰 때는 다음 명령을 씁니다. `plan`은 실행 범위를 표시합니다.

```bash
python3 participant/ops/atlas_clean_server.py plan
python3 participant/ops/atlas_clean_server.py restore --data-only --revision 981a4dbbba554c744e412575a9678d2bbf627a08
python3 participant/ops/atlas_clean_server.py verify
```

11/30 마감 revision의 데이터 아카이브는 약 9.7 GiB입니다. 다운로드 캐시와 압축 해제 후 데이터, 작업용 임시 공간을 확보합니다. GPU 서버에는 Isaac 이미지·자산 여유 공간도 필요합니다. `restore`는 파일 크기·SHA-256 및 캡처 내부 매니페스트를 검증합니다. `verify`는 로컬에서 원장·스킬·분석·관제 SQLite, QC 전이 수, 최초·마지막 영상 프레임, 각 `policy.hdf5`와 `audit.hdf5`의 SHA-256을 확인합니다. 마지막 JSON에 Git SHA, HF SHA, 검증한 시연 수, 스킬 구간 수, 대기 중인 실제 run ID가 인쇄됩니다. 11/30 마감 시 운영 디렉터리와 분리한 새 checkout에서 실제로 복원했습니다. QC 완료 시연 23개, HDF5 46개의 해시, 검증된 스킬 구간 22개와 수집 중지 상태를 확인했습니다. 새 GPU 호스트의 드라이버·인증·터널 연결은 해당 호스트에서 점검합니다. [11/30 비공개 체크포인트](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/tree/981a4dbbba554c744e412575a9678d2bbf627a08)

G2의 과거 슬롯 연습과 G3의 좌우 분기는 `output/atlas-continuations/<run_id>/`에 자체 원장·행동·신규 프레임과 검증된 롤아웃을 보관합니다. 클린 서버 복원 시 각 분기의 정책·감사 HDF5와 신규 전이 수를 별도로 확인합니다. G3 첫 좌측의 원본 239전이 재생은 신규 전이에서 제외합니다. 다음 라운드로 승계한 물리 슬롯은 독립 복원 후 정착 판독과 함께 검증합니다. 부모 검증 보고서의 해시, 실제 참조한 슬롯과 수령증 해시, 복원 후 0스텝과 종료 프레임을 대조합니다. 검증 결과의 `qc_captures`는 새 테이블 시연 수이고 `qc_continuations`는 이어하기 수입니다.

G3의 37·38번부터 실제 실행이 끝나면 마지막으로 확인한 로컬 전이에서 물리를 정지하고 종료 슬롯을 저장합니다. 비공개 `output/atlas-continuations/<run_id>/terminal-slot.json`의 `saved`, `step`, `sha256`으로 저장 여부와 파일을 확인합니다. 전이 번호가 0일 때도 실제 출발 장면이 열린 경우 저장할 수 있습니다. 슬롯의 NPZ와 수령증, 마지막 카메라 프레임은 함께 백업합니다. 저장 실패나 물리 엔진 비정상 종료는 원장의 저장 결과를 확인합니다.

다음 라운드로 물려준 자세에는 별도로 `end-source.json`과 `end-validation.json`이 있습니다. 마지막 동작에서 두 손목이 가려져 판독하기 어렵더라도 종료 슬롯은 분석용으로 보존합니다. 소매 진전을 승계하려면 원본과 복원 후 정착 장면에서 같은 접촉을 확인해야 합니다.

## GPU·도구·스킬 준비

전체 복원은 기존 `participant/ops/bootstrap.sh --install`로 NVIDIA/Docker 상태, 고정 Python 패키지, Codex CLI 0.166.0과 격리 actor 이미지, 공식 Isaac 빌드·자산 준비·스모크 테스트를 진행합니다. 스모크 테스트는 환경 점검용 물리 실행입니다. 새 dressing 시연은 `resume` 후부터 등록됩니다. Brev 이미지는 Ubuntu, NVIDIA 드라이버와 Container Toolkit, 동작하는 Docker, git, curl, xauth, flock, npm, ffmpeg/libx264를 갖춰야 합니다. 일반 Python 3와 venv를 사용할 수 있으면 uv가 없는 경우 로컬 도구 환경에 설치합니다. 필수 드라이버나 Docker 접근권한이 필요한 경우 아래 환경 가이드에서 해당 호스트 단계를 먼저 완료합니다. [공식 호스트 설치](../competition/SETUP.md) · [검증한 사양](atlas-environment.json)

클린 서버에서 로봇 조작, 독립 영상 판독, 오프라인 분석은 기본적으로 **GPT‑6.2 Sol Ultra**(`gpt-6.2-sol`, 추론 강도 `ultra`)를 사용합니다. 개발용 Codex의 도구 목록과 별개로, 런타임이 쓰는 로봇 동작 예시·성공 및 실패 증거는 `output/atlas/skills.json`에 복원됩니다. 고정한 블록 조건과 카드 ID는 `campaign.json`, 다음 가설은 `analyst.json`과 `analyst/block-*.json`, 복원 연습 증거는 `output/atlas-practice/`에 있습니다. 새 Codex 세션은 저장소 `AGENTS.md`와 복원된 원장에서 다음 회차의 문맥을 얻습니다.

## 사용자가 재개를 요청했을 때

```bash
python3 participant/ops/atlas_clean_server.py resume
```

재개 명령은 `hf auth login`을 사용할 수 있도록 CLI를 자동 준비합니다. 두 레인의 로봇 조작과 독립 영상 판독에는 GPT‑6.2 Sol Ultra(`gpt-6.2-sol`, `ultra`)가 자동 적용됩니다. 시연이 시작되면 `output/atlas/campaign.json`에서 양쪽 실행의 `model`·`effort`와 `review_model`·`review_effort`를 각각 확인합니다.

이 명령에서 필요할 때만 Codex 기기 로그인을 요청합니다. 서비스가 사용할 Unix 계정의 모델 접근권한, 비공개 HF 데이터셋 쓰기 권한, systemd 서비스 설치를 위한 sudo가 필요합니다. 데이터 전용 복원이었다면 먼저 GPU 환경 준비를 마칩니다. 새 서버가 확인한 원격 revision이 달라졌으면 기존 호스트의 최종 백업을 확인하고 최신 snapshot으로 새 checkout에 복원합니다. 두 호스트가 같은 데이터셋을 동시에 쓰지 않도록 기존 수집 호스트를 먼저 마감합니다.

감독을 보류 상태로 시작해 이전 종료·대기 행을 정리하고, 사용자의 명시적 명령으로만 두 레인을 엽니다. 마감된 원장은 이전 창을 이력에 남긴 뒤 `until_feedback`으로 수집합니다. 진행 중인 창이 복원되면 기존 설정을 따릅니다. 비공개 백업 서비스와 독립 체크포인트 연습 타이머도 이때 시작합니다.

## 휴대폰 관제실 재연결

```bash
python3 participant/ops/atlas_clean_server.py connect
```

관제실 원본·HTTPS 터널과 종료 갤러리 게시 서비스를 설치합니다. 갤러리 게시 자격이 없는 새 호스트에서는 소유자 서비스 토큰 입력을 요청합니다. 기존 개인 Site의 `PHYRC_ORIGIN`과 `PHYRC_ORIGIN_KEY`를 새 호스트의 터널·키로 연결하고 비공개 배포하면 기존 휴대폰 주소에서 새 서버를 볼 수 있습니다. 사이트 소유자 권한이 필요한 이 단계는 HF 인증과 별도입니다. 시크릿 값은 서비스 비밀 관리 기능에서 입력합니다. [관제실 접속과 터널 전환](atlas-observatory.ko.md#클린-서버와-https-연결)

## 중간 상태 복원 검증

`phyrc-atlas-restore-practice.timer`는 2분마다 독립 카메라 검사를 통과해 저장된 중간 상태를 확인합니다. 검증할 후보가 여러 개면 가장 진전된 단계를 선택합니다. 전용 시뮬레이터에서 복원 후 90 제어 틱을 안정화하고, 원래 지지하던 손의 5스텝 리프트와 2스텝 이완을 실행합니다. 기본 판독 모델은 GPT‑6.2 Sol Ultra이며, 원래 장면과 세 복원 장면에서 같은 접촉이 유지되는지 확인합니다. 기준 자세에서 병진 오차 20 mm 이내, 회전 오차 5도 이내, 파지 명령 일치, 시험할 집게마다 상향 변위 1 mm 이상, 두 카메라 이상의 지지 증거를 모두 확인할 때 `validated`로 기록합니다.

결과와 원본·복원·리프트·이완의 5분할 JPEG는 `output/atlas-practice/<run>/<gate>-<step>/`에 남습니다. 각 상태의 검증 결과는 한 번 기록하고, 기술 오류에 한해 자동으로 두 번 더 시도합니다. 복원 연습은 좌우 새 시연의 점수·시드·학습 승인 통계에서 제외합니다. GPU 여유 메모리 16 GiB, 호스트 여유 메모리 18 GiB 또는 CPU 여유가 부족하면 다음 검사로 미룹니다.

시연 7의 105스텝에서는 카메라에서 양손 지지가 유지됐지만 복원 중 집게가 52.2 mm 이동했습니다. 같은 시연의 동작을 독립 환경에서 다시 실행하고 25스텝을 중립으로 두자 양쪽 집게의 속도가 낮아졌습니다. 이때 얻은 **새 130스텝 경계**는 복원 오차 3.20 mm와 2.97 mm로 통과했습니다. 이처럼 카메라에서 접촉을 확인했지만 원래 경계의 자세 검증이 보류된 경우, 새 슬롯 우선 검사가 끝나고 원본 HDF5가 QC를 통과하면 별도 자식 상태를 시험합니다. 5스텝 동안 집게 이동이 3 mm 이하이고 양쪽 리프트의 속도가 0.015 m/s 이하인 구간이 연속 두 번 나타날 때 저장하며 최대 60스텝까지 기다립니다. 자식 결과는 `stabilized/report.json`에 비교 기준과 원본 슬롯 해시를 함께 기록합니다.

복원 연습은 좌우 시연의 실제 동작 요청이 끝날 때까지 다음 물리 명령을 기다립니다. 연습 동작 묶음은 최대 5스텝이며 양보한 누적 시간은 보고서의 `yielded_to_fresh_wall_s`로 확인할 수 있습니다.

자동 작업은 복원된 원장의 `collection_window.deadline_at`과 `output/atlas/drain.json`을 시작 전과 매 물리 명령 전에 확인합니다. 창 종료나 드레인 이후에는 이미 전달한 명령의 응답까지 기록하고 `stopped_by_window`로 마감합니다. 모델 판독·QC·백업은 확보한 자료로 마칠 수 있습니다. 다음 날 수동 재생 명령을 실행할 때는 이전 수집 창의 종료 시각에 구애받지 않습니다.

검증된 상태부터 기본 조작 모델인 GPT‑6.2 Sol Ultra가 다음 한 단계만 연습합니다. 두 카메라에서 기존 접촉을 확인한 뒤 2~5스텝 시험과 중립 2스텝을 실행합니다. 독립 검토기가 새 단계 유지에 동의하면 즉시 마감하며 접촉 시험은 최대 4개 결정·28전이입니다. 손 앞으로 먼 거리를 이송할 때만 최초 3회에 6~12스텝의 준비 이동을 허용하고 마지막 2~5스텝에서 검증합니다. 이 경우에도 전체 한도는 4개 결정·49전이입니다. 원래 7/105에서 파생된 130스텝 상태는 첫 연습에서 양쪽 리프트를 5스텝 실행하고 2스텝 안정화한 뒤 `opening_lifted`를 세 카메라에서 확인했습니다. 실제 동작은 `next-opening_lifted/actions.json`, 모든 카메라 프레임은 `frames/`, 전수 QC를 거친 RGB-D·행동 HDF5는 `rollout/`에 보관합니다. 연습에서 획득한 새 슬롯은 `earned-<gate>-<hash>/report.json`에서 별도로 독립 복원 검사를 통과해야 다음 단계 출발에 쓰입니다.

클린 서버에서 HF 복원과 초기 환경 설정 후 다음 명령으로 이 7전이를 같은 슬롯에서 다시 실행할 수 있습니다. 기존 기록과 분리된 `output/atlas-practice-replays/`에 실제 재생 프레임·종료 패드 오차를 남깁니다. 이미 연습 중이면 단일 실행 잠금으로 `practice_busy`가 표시됩니다.

```bash
PYTHONPATH=.:src/PhyRC_Sim .venv/bin/python -m participant.ops.atlas_gate_practice --replay output/atlas-practice/atlas-demo0007-a01/two_supported_grasps-000105/stabilized/next-opening_lifted/report.json
```

```bash
systemctl list-timers phyrc-atlas-restore-practice.timer --no-pager
```

## 백업 범위와 확인

11월 30일 마감 원장은 `mode=until_feedback`, `status=drained`, `deadline_at=null`로 보존합니다. 위의 `resume` 명령이 다시 수집할 때 새 창을 엽니다. 이미 진행 중인 시간제 관측을 이 모드로 바꿀 때는 `.venv/bin/python participant/ops/dressing_atlas.py --continue-until-feedback`를 사용합니다. 사용자가 전체 마감을 요청하면 `--drain`이 현재 행동 경계에서 시연을 마감합니다.

시간을 정한 수집은 첫 새 시연을 시작한 시각과 마감 시각을 `output/atlas/campaign.json`에 기록합니다. 마감 뒤에는 다음 시연이 대기 상태가 됩니다. 복원한 서버에서도 마감된 회차를 그대로 리뷰할 수 있습니다. 이후 **새 관측 시간을 열기로 결정했을 때**, 두 레인이 정상 마감된 것을 확인한 뒤 다음 순서로 실행하면 첫 시연부터 시간을 셉니다.

```bash
sudo systemctl stop phyrc-dressing-atlas.service
.venv/bin/python participant/ops/dressing_atlas.py --resume
.venv/bin/python participant/ops/dressing_atlas.py --collect-for-minutes 120
sudo systemctl start phyrc-dressing-atlas.service
```

같은 데이터셋의 다음 번호, 이미 검증한 카드, 채택한 방법과 진행 중인 비교는 캠페인 원장에서 이어집니다. 비공개 백업에서 `output/atlas/skills.json`은 동작별 재사용 근거, `output/atlas/analyst/`는 다음 동작 선택의 근거, `output/atlas-practice/`는 복원 시험에 대응합니다.

백업 서비스는 120초 간격으로 변경을 확인합니다. 캠페인 번호·목표·시도 이력, 실행 프롬프트, 공개 카메라 JPEG, 리뷰 저널과 클립, 누적 GPU·처리속도 측정 SQLite, 정책 소스를 revision 하나로 고정합니다. 전수 QC를 통과한 종료 시연은 기존 보존 절차의 HDF5, 감독 평가, 체크포인트, 검증 리포트와 소스 스냅샷을 묶어 해시와 함께 올립니다. 계정 인증과 수집기 내부 세션 로그는 서버에 둡니다. `output/atlas-backup/revision`은 마지막으로 원격 읽기까지 확인한 revision입니다. 서비스 오류는 재시도와 함께 journal에 남습니다. 구간 수집 중 서버를 갑자기 잃으면 마지막 업로드 이후의 자료가 유실될 수 있습니다.

```bash
systemctl status phyrc-atlas-backup.service --no-pager
journalctl -u phyrc-atlas-backup.service -n 10 --no-pager
cat output/atlas-backup/revision
```

계획된 이전 시 drain 명령이 현재 행동 경계를 기다리고 두 시연을 마감해 QC를 끝낼 때까지 기다립니다. 종료 후 마지막 백업을 실행해 revision을 남깁니다.

```bash
.venv/bin/python participant/ops/dressing_atlas.py --drain
sudo systemctl stop phyrc-dressing-atlas.service
sudo systemctl stop phyrc-atlas-backup.service
.venv/bin/python scripts/atlas_backup.py sync
cat output/atlas-backup/revision
```

기존 고화질 Pilot 영상은 [갤러리](../gallery/pilot45/README.ko.md)의 원본·변환 절차를 따릅니다. HTTPS 게시 및 새 호스트 연결 절차는 저장소 첫 페이지에서 확인합니다.

## 11월 30일 방법 전환 · 1·2에서 3·4로

1·2 원본의 고정 HF revision은 [265e44fd](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/tree/265e44fd2dd98a189c90416a24d37854884470cf)입니다. 두 원본, 평가, 274·254전이의 전수 QC, 종료 시점을 포함한 MP4·GIF를 보존했습니다. 새 마감 판정은 [계획을 기록한 main 커밋](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/commit/d6535859c0577a374299b538746c5b5dfd2b061f) 이후의 회차에 적용합니다.

다음 명령은 1·2 정상 마감 뒤 두 레인이 대기 상태이고 3·4가 아직 시작되지 않은 원장에 적용하는 일회성 전환입니다. `--next-pair`는 원본 행을 보존하고 3·4에 새 run ID를 배정합니다. 일반 재접속과 이후의 클린 서버 복원에는 위의 일반 재개 절차를 사용합니다.

```bash
.venv/bin/python participant/ops/dressing_atlas.py --drain
sudo systemctl stop phyrc-dressing-atlas.service
.venv/bin/python participant/ops/dressing_atlas.py --next-pair
sudo systemctl start phyrc-dressing-atlas.service
.venv/bin/python participant/ops/dressing_atlas.py --resume
```

실행 뒤 `output/atlas-live/state.json`에서 좌 3/우 4, 새 방법 버전, 시작 후 증가하는 전이를 확인합니다. 각 레인의 `run_metadata.json`에서 실제 reset 조건을 확인합니다. 카메라 검토와 실행/검토 모델 시간은 회차별 추적에 남고 종료 평가는 HDF5 QC 이후 확정합니다.

## 기존 9·10 피드백 대기를 자동 회복으로 전환

이전 버전에서 실험 정체로 두 레인이 대기 중이었다면 아래 명령으로 같은 회차 번호와 원장을 이어갑니다. 이 전환은 시작 전 대기 상태에서 한 번만 필요합니다. 이후 회차는 서비스를 켜 두면 자동으로 배정됩니다. 실행 중 사용자 피드백은 요청이 있을 때만 해당 레인의 다음 검토 경계에서 전달합니다.

```bash
sudo systemctl stop phyrc-dressing-atlas.service
.venv/bin/python participant/ops/dressing_atlas.py --activate-recovery
sudo systemctl start phyrc-dressing-atlas.service
```

상태 JSON의 시연 번호와 활동, 실제 reset의 시드·테이블·마찰을 확인합니다. 복구 시 관제실에는 차수, 준비 동작 수, 독립 검증 결과와 종료 사유가 표시됩니다. 환경·모델 오류에 따른 기술 대기는 실험 정체와 구분해 복구합니다. [회복 기준과 증거](atlas-rapid-review.ko.md#atlas-910)
