# Atlas 단계별 백업과 복원

시연을 이어가며 비공개 Hugging Face 데이터셋의 `atlas-priority-20261204` 브랜치에 우선 복원 묶음과 종료 시연을 올립니다. 우선 복원 묶음에는 양쪽의 저장 자세, 원래 파지, 해당 시점까지의 동작 기록과 실행 코드가 들어 있습니다. 신규 서버에서는 이 묶음을 받아 GPU와 자산을 준비하는 동안 완료된 시연을 개별적으로 복원할 수 있습니다. [비공개 백업 브랜치](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/tree/atlas-priority-20261204)

## 1. 양측 저장 자세 먼저

새 Git checkout과 별도의 작업 디렉터리를 사용합니다. `hf auth login`을 마치고 호스트 Python에 `huggingface_hub`를 설치합니다. 브랜치의 최신 리비전을 확인해 `priority_revision`에 40자리 커밋을 지정합니다. 같은 리비전의 색인과 ZIP을 다운로드하고, ZIP 전체의 해시를 확인한 뒤에만 파일을 엽니다. [GitHub 저장소](https://github.com/leonyoon-3dai/PhyRC_2027_phase1)

```bash
repo=leonayoon/phyrc-dressing-atlas
priority_revision=$(python3 -c \
  'from huggingface_hub import HfApi; import sys; print(HfApi().dataset_info(sys.argv[1], revision="atlas-priority-20261204").sha)' "$repo")
recovery_dir=$(mktemp -d)
index=$(hf download "$repo" priority/index.json --repo-type dataset --revision "$priority_revision")
read -r archive_name archive_sha < <(python3 -c \
  'import json,sys; a=json.load(open(sys.argv[1]))["archive"]; print(a["path"], a["sha256"])' "$index")
archive=$(hf download "$repo" "$archive_name" --repo-type dataset --revision "$priority_revision")
printf '%s  %s\n' "$archive_sha" "$archive" | sha256sum --check
```

저장소의 우선 복원 도구를 이미 가져온 경우 `atlas_priority_remote fetch-priority`가 이 다운로드와 검증을 함께 처리합니다. 새 checkout이 GitHub 기준 코드만 갖고 있는 경우에는 SHA-256 검증을 통과한 ZIP에서 아래 파일만 임시 경로에 복사해 복원 도구를 실행합니다. `$checkout`은 새 저장소의 절대 경로입니다.

```bash
python3 - "$archive" "$archive_sha" "$recovery_dir" <<'PY'
import hashlib
from pathlib import Path
import sys
from zipfile import ZipFile

archive, expected, recovery_dir = sys.argv[1:]
with open(archive, 'rb') as stream:
    if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
        raise SystemExit('Archive SHA-256 mismatch')
bootstrap = Path(recovery_dir) / 'bootstrap'
files = (
    'participant/ops/atlas_handoff_source.py',
    'participant/ops/atlas_priority_handoff.py',
    'participant/ops/atlas_priority_recovery.py',
    'participant/collection/checkpoint.py',
)
with ZipFile(archive) as z:
    for name in files:
        target = bootstrap / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(z.read('source/' + name))
PY

(cd "$recovery_dir/bootstrap" && python3 -m participant.ops.atlas_priority_handoff \
  extract "$archive" "$recovery_dir/priority")
manifest="$recovery_dir/priority/handoff-manifest.json"
base_commit=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["code_commit"])' "$manifest")
manifest_sha=$(sha256sum "$manifest" | cut -d ' ' -f1)
git -C "$checkout" switch --detach "$base_commit"
(cd "$recovery_dir/bootstrap" && python3 -m participant.ops.atlas_priority_recovery source \
  --bundle-dir "$recovery_dir/priority" --manifest-sha256 "$manifest_sha" --checkout "$checkout")
```

`handoff-manifest.json`의 `lanes`에서 각 시연 번호, 전이 및 파지 기록을 확인합니다. 대응하는 `output/atlas-continuations/…/frames/`의 JPG로 저장 장면을 바로 볼 수 있습니다. 종료 자세가 다음 출발점으로 지정돼 있으면 `handoff/campaign.json`에 전이와 체크포인트 해시가 기록됩니다. GPU 준비를 마친 새 호스트에서는 아래 진입점으로 저장 자세를 열고 **0전이**에서 파지 명령과 원본 옷감 부착점을 검사할 수 있습니다. 현재 운영 서버에서는 실행하지 않습니다. [GPU와 자산 구성](atlas-server.ko.md#gpu도구스킬-준비)

```bash
cd "$checkout"
.venv/bin/python -m participant.ops.atlas_priority_recovery probe \
  --bundle-dir "$recovery_dir/priority" --manifest-sha256 "$manifest_sha" --lane left
```

## 2. 필요한 종료 시연 받기

개별 복원 묶음에는 해당 시연의 전체 HDF5, QC 기록, 동작과 저장 자세가 포함됩니다. 시작점의 근거를 살펴볼 때는 해당 시연 ID부터 다운로드합니다. 아래 명령은 검증을 통과한 파일을 새 디렉터리에 설치합니다. `--run`을 바꾸면 다른 시연을 독립적으로 받을 수 있습니다.

```bash
.venv/bin/python -m participant.ops.atlas_priority_remote fetch-run \
  --run atlas-demo0261-a01 --revision "$priority_revision" --dest "$recovery_dir/261"
```

## 3. 고정된 이력 이어서 받기

`history_revision`은 우선 복원 묶음과 독립된 `main`의 이력 리비전입니다. 시연 번호를 여러 번 지정하면 필요한 기록부터 받을 수 있습니다. 전체 이력이 필요해지면 새 경로에 `--full`을 사용합니다. 단계별 작업 경로는 서로 덮어쓰지 않습니다.

```bash
history_revision=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["history_revision"])' "$manifest")
.venv/bin/python -m participant.ops.atlas_priority_remote history \
  --run atlas-demo0214-a01 --revision "$history_revision" --dest "$recovery_dir/history-214"
```

## 수집 서버 인계

우선 복원 묶음은 시연 진행 중의 저장점으로 만든 `live_preparation`입니다. 실제 수집 서버를 넘길 때는 종료 지시 뒤 양측 마지막 자세, QC, 수집 상태 및 그동안 추가된 이력을 최종 스냅샷으로 확인합니다. 기존 `atlas_clean_server restore`, `verify`, `resume` 흐름에서 이 스냅샷을 사용합니다. 이번 준비의 기본 이력 리비전 이후에는 개별 백업이 생긴 시연과 아직 최종 마감 스냅샷에 포함되어야 할 시연이 있습니다. [표준 서버 복원과 재개](atlas-server.ko.md)

12월 4일 마감 브랜치는 `atlas-final-20261204`입니다. 마감 브랜치의 `snapshot.json`이 올라온 뒤 아래 명령을 실행하면 전체 운영 데이터를 새 checkout에 복원합니다. 이 새 호스트의 자동 백업도 같은 브랜치로 이어집니다. 명시적인 `resume` 전까지는 로봇 동작을 시작하지 않습니다.

```bash
final_branch=atlas-final-20261204
final_revision=$(python3 -c \
  'from huggingface_hub import HfApi; import sys; print(HfApi().dataset_info(sys.argv[1], revision=sys.argv[2]).sha)' \
  "$repo" "$final_branch")
cd "$checkout"
python3 participant/ops/atlas_clean_server.py restore --data-only \
  --backup-branch "$final_branch" --revision "$final_revision"
python3 participant/ops/atlas_clean_server.py verify
```

12월 4일 양측 반복 계획은 `output/atlas/next-session.json`에 들어 있습니다. 좌측은 261번의 392전이에서 263번의 48전이 동작을, 우측은 264번의 160전이에서 266번의 256전이 동작을 반복합니다. 각 종료 자세와 반복의 출발 자세를 이 파일에서 확인할 수 있습니다.
