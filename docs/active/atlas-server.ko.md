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

`phyrc-atlas-restore-practice.timer`는 2분마다 독립 카메라 검사를 통과해 저장된 중간 상태를 확인합니다. 검증할 후보가 여러 개면 가장 진전된 단계를 선택합니다. 전용 시뮬레이터에서 복원 후 90 제어 틱을 안정화하고, 원래 지지하던 손의 5스텝 리프트와 2스텝 이완을 실행합니다. GPT-6.2-Astra ultra가 원래 장면과 세 복원 장면에서 같은 접촉이 유지되는지 판독합니다. 로봇 자세 오차·실측 변위·두 시점 이상의 카메라 증거와 함께 `validated`, `lost` 또는 `uncertain`을 기록합니다.

결과와 원본·복원·리프트·이완의 5분할 JPEG는 `output/atlas-practice/<run>/<gate>-<step>/`에 남습니다. 각 상태의 검증 결과는 한 번 기록하고, 기술 오류에 한해 자동으로 두 번 더 시도합니다. 복원 연습은 좌우 새 시연의 점수·시드·학습 승인 통계에서 제외합니다. GPU 여유 메모리 16 GiB, 호스트 여유 메모리 18 GiB 또는 CPU 여유가 부족하면 다음 검사로 미룹니다.

```bash
systemctl list-timers phyrc-atlas-restore-practice.timer --no-pager
```

## 백업 범위와 확인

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
