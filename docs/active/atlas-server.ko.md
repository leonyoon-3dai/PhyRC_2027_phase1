# Dressing Atlas 서버 복원

기준 Git 커밋은 `21e3f8c256144cba65fbcd9dda56c94e23600a0e`이며, 새 수집기·페이지 소스와 캠페인 이력은 [비공개 Atlas 데이터셋](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas)에 함께 저장합니다. 같은 서버에서 서비스 재시작 시 기존 작업 디렉터리와 ledger를 그대로 사용합니다. 시뮬레이터와 저장소 소스를 다시 준비하는 아래 절차는 빈 서버용입니다. Ubuntu x86_64, RTX GPU, NVIDIA Container Toolkit·Docker, FFmpeg(libx264), xauth, Node/npm, uv가 필요합니다. [환경 검증 기록](atlas-environment.json)에 기록한 서버는 L40 46,068 MiB, 시스템 RAM 70 GiB, 드라이버 595.91.07입니다.

## 새 서버에서 소스와 이력 복원

아래 명령을 저장소의 상위 디렉터리에서 실행합니다. 이전 호스트의 수집과 백업을 먼저 마감하고 가장 최근 백업의 revision을 기록합니다. 작업 중단 후 새 서버에서는 보존된 시연 번호와 시도 이력을 이어갑니다. 열려 있던 HDF5는 검증된 종료 기록에 포함되지 않으므로 해당 시연은 새 reset과 시도 ID를 사용합니다.

```bash
git clone https://github.com/leonyoon-3dai/PhyRC_2027_phase1.git
cd PhyRC_2027_phase1
git checkout --detach 21e3f8c256144cba65fbcd9dda56c94e23600a0e
command -v hf >/dev/null || uv tool install huggingface_hub==2.5.0
hf auth whoami || hf auth login
atlas_revision=$(hf datasets info leonayoon/phyrc-dressing-atlas --expand sha --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["sha"])')
atlas_restorer=$(hf download leonayoon/phyrc-dressing-atlas source/scripts/atlas_backup.py --repo-type dataset --revision "$atlas_revision" --quiet)
install -m 755 "$atlas_restorer" scripts/atlas_backup.py
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python huggingface_hub==2.5.0
.venv/bin/python scripts/atlas_backup.py restore --revision "$atlas_revision"
participant/ops/bootstrap.sh --install
.runtime/codex-0.166.0/node_modules/.bin/codex login status || .runtime/codex-0.166.0/node_modules/.bin/codex login --device-auth
participant/ops/start_atlas_backup.sh
participant/ops/start_dressing_atlas.sh
participant/ops/start_atlas_restore_practice.sh
.venv/bin/python participant/ops/dressing_atlas.py --resume
participant/ops/start_atlas_gallery.sh
```

갤러리 설치 도구는 새 호스트에서 소유자 Site 서비스 토큰을 숨김 입력으로 한 번 받습니다. 이후에는 부팅할 때 게시 서비스가 자동으로 시작되어 기존 비공개 갤러리와 복원한 종료 이력을 대조합니다. 토큰은 각 호스트의 root 전용 파일로 관리합니다. [갤러리 자동 게시와 토큰 교체](atlas-observatory.ko.md#자동-게시와-서버-이전)

## 중간 상태 복원 검증

`phyrc-atlas-restore-practice.timer`는 2분마다 독립 카메라 검사를 통과해 저장된 중간 상태를 확인합니다. 검증할 후보가 여러 개면 가장 진전된 단계를 선택합니다. 전용 시뮬레이터에서 복원 후 90 제어 틱을 안정화하고, 원래 지지하던 손의 5스텝 리프트와 2스텝 이완을 실행합니다. GPT-6.2-Astra ultra가 원래 장면과 세 복원 장면에서 같은 접촉이 유지되는지 판독합니다. 기준 자세에서 병진 오차 20 mm 이내, 회전 오차 5도 이내, 파지 명령 일치, 시험할 집게마다 상향 변위 1 mm 이상, 두 카메라 이상의 지지 증거를 모두 확인할 때 `validated`로 기록합니다.

결과와 원본·복원·리프트·이완의 5분할 JPEG는 `output/atlas-practice/<run>/<gate>-<step>/`에 남습니다. 각 상태의 검증 결과는 한 번 기록하고, 기술 오류에 한해 자동으로 두 번 더 시도합니다. 복원 연습은 좌우 새 시연의 점수·시드·학습 승인 통계에서 제외합니다. GPU 여유 메모리 16 GiB, 호스트 여유 메모리 18 GiB 또는 CPU 여유가 부족하면 다음 검사로 미룹니다.

시연 7의 105스텝에서는 카메라에서 양손 지지가 유지됐지만 복원 중 집게가 52.2 mm 이동했습니다. 같은 시연의 동작을 독립 환경에서 다시 실행하고 25스텝을 중립으로 두자 양쪽 집게의 속도가 낮아졌습니다. 이때 얻은 **새 130스텝 경계**는 복원 오차 3.20 mm와 2.97 mm로 통과했습니다. 이처럼 카메라에서 접촉을 확인했지만 원래 경계의 자세 검증이 보류된 경우, 새 슬롯 우선 검사가 끝나고 원본 HDF5가 QC를 통과하면 별도 자식 상태를 시험합니다. 5스텝 동안 집게 이동이 3 mm 이하이고 양쪽 리프트의 속도가 0.015 m/s 이하인 구간이 연속 두 번 나타날 때 저장하며 최대 60스텝까지 기다립니다. 자식 결과는 `stabilized/report.json`에 비교 기준과 원본 슬롯 해시를 함께 기록합니다.

복원 연습은 좌우 시연의 실제 동작 요청이 끝날 때까지 다음 물리 명령을 기다립니다. 연습 동작 묶음은 최대 5스텝이며 양보한 누적 시간은 보고서의 `yielded_to_fresh_wall_s`로 확인할 수 있습니다.

자동 작업은 복원된 원장의 `collection_window.deadline_at`과 `output/atlas/drain.json`을 시작 전과 매 물리 명령 전에 확인합니다. 창 종료나 드레인 이후에는 이미 전달한 명령의 응답까지 기록하고 `stopped_by_window`로 마감합니다. 모델 판독·QC·백업은 확보한 자료로 마칠 수 있습니다. 다음 날 수동 재생 명령을 실행할 때는 이전 수집 창의 종료 시각에 구애받지 않습니다.

검증된 상태부터 GPT-6.2-Astra ultra가 다음 한 단계만 연습합니다. 두 카메라에서 기존 접촉을 확인한 뒤 2~5스텝 시험과 중립 2스텝을 실행합니다. 독립 검토기가 새 단계 유지에 동의하면 즉시 마감하며 접촉 시험은 최대 4개 결정·28전이입니다. 손 앞으로 먼 거리를 이송할 때만 최초 3회에 6~12스텝의 준비 이동을 허용하고 마지막 2~5스텝에서 검증합니다. 이 경우에도 전체 한도는 4개 결정·49전이입니다. 원래 7/105에서 파생된 130스텝 상태는 첫 연습에서 양쪽 리프트를 5스텝 실행하고 2스텝 안정화한 뒤 `opening_lifted`를 세 카메라에서 확인했습니다. 실제 동작은 `next-opening_lifted/actions.json`, 모든 카메라 프레임은 `frames/`, 전수 QC를 거친 RGB-D·행동 HDF5는 `rollout/`에 보관합니다. 연습에서 획득한 새 슬롯은 `earned-<gate>-<hash>/report.json`에서 별도로 독립 복원 검사를 통과해야 다음 단계 출발에 쓰입니다.

클린 서버에서 HF 복원과 초기 환경 설정 후 다음 명령으로 이 7전이를 같은 슬롯에서 다시 실행할 수 있습니다. 기존 기록과 분리된 `output/atlas-practice-replays/`에 실제 재생 프레임·종료 패드 오차를 남깁니다. 이미 연습 중이면 단일 실행 잠금으로 `practice_busy`가 표시됩니다.

```bash
PYTHONPATH=.:src/PhyRC_Sim .venv/bin/python -m participant.ops.atlas_gate_practice --replay output/atlas-practice/atlas-demo0007-a01/two_supported_grasps-000105/stabilized/next-opening_lifted/report.json
```

```bash
systemctl list-timers phyrc-atlas-restore-practice.timer --no-pager
```

## 백업 범위와 확인

11월 30일 현재 캠페인은 `mode=until_feedback`, `status=running`, `deadline_at=null`로 자동 수집합니다. 같은 원장을 복원하면 피드백까지 계속하는 설정도 이어집니다. 이미 진행 중인 시간제 관측을 이 모드로 바꿀 때는 `.venv/bin/python participant/ops/dressing_atlas.py --continue-until-feedback`를 사용합니다. 사용자가 전체 마감을 요청하면 `--drain`이 현재 행동 경계에서 시연을 마감합니다.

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
