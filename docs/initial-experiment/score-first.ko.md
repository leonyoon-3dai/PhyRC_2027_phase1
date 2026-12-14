# V8 이후 클린 GPU 서버에서 이어가기

[홈](../../README.md) · [시연부터 V8까지](from-demos-to-submission.ko.md) · [실험 원장](score-first-log.ko.md#v8) · [복원](#restore) · [다음 실험](#first-run) · [제출 후보 검증](#candidate)

**2026년 12월 14일 한국시간 기준으로 V8과 독립 판독까지 완료했습니다.** 사용자가 직접 영상을 검토하고 새 서버에서 피드백을 전달합니다. 자동으로 시작할 작업은 없습니다. 복원만 요청했다면 [검증](#verify)에서 멈춥니다.

| 무엇을 확인했나 | 어디서 이어가나 |
|---|---|
| 12월 10일에 A 모델 2개를 학습하고 개발 진단 6건을 마쳤습니다. | [훈련 기록](training.ko.md)과 [당시 영상](README.md#새-실험-결과)을 재사용합니다. |
| 12월 13~14일에 π0.5 접근 1건, Astra 6.3 뒤집기 1건, 로컬 제어 16건까지 총 18건을 추가로 확인했습니다. | [개발 기록](score-first-log.ko.md)과 [V6~V7](from-demos-to-submission.ko.md#v6-v7)·[V8 영상](from-demos-to-submission.ko.md#v8)을 비교합니다. |
| V8은 배치 18207에서 픽업 5점, 첫 소매 0점으로 총 **5/50점**입니다. 46.15초부터 양쪽 손목 통과를 확인할 수 없어 13.85초 동안 중립 명령을 유지했습니다. | 다음 과제는 첫 소매 득점입니다. 구체적인 변경은 사용자 분석을 반영해 정합니다. 새 학습, 보류 배치 평가, 제출은 대기 중입니다. |

## 1. 새 서버에서 사용자가 할 일

[Codex 설치 및 로그인](../codex-install.md)을 따라 `main`을 복제합니다. 원격 서버에서 브라우저가 열리지 않으면 [기기 코드 로그인](https://developers.openai.com/codex/auth/)을 사용합니다. 로그인 후 저장소 디렉터리에서 실행합니다.

```bash
cd /home/shadeform/PhyRC_2027_phase1
codex login status
codex --yolo --no-alt-screen
```

이전 서버의 Bash 설정은 새 서버에 따라오지 않습니다. [CLI 옵션 설명](https://developers.openai.com/codex/cli/reference/)에 따르면 `--no-alt-screen`은 터미널 스크롤 기록을 유지하고 `--yolo`는 승인 절차와 샌드박스를 해제합니다. 외부에서 격리한 서버에서만 두 옵션을 함께 사용합니다. 보호 설정을 유지하려면 `codex --no-alt-screen`으로 실행합니다.

**아래 문장의 대괄호 안을 채워 Codex에 전달합니다.**

> AGENTS.md와 docs/initial-experiment/score-first.ko.md를 읽고 V8까지의 비공개 백업을 복원·검증해 주세요. 내 분석은 [영상 시각·관찰 내용]입니다. [바꿀 동작과 판정 기준]을 반영해 다음 개발 실험을 진행해 주세요. 기존 실행을 반복하거나 Codabench에 업로드하지 마세요.

먼저 자료만 보려면 “V8까지 복원하고 검증 결과만 알려 주세요. 실험은 아직 시작하지 마세요.”라고 입력합니다. 비공개 백업 접근을 위해 Hugging Face 로그인이 필요할 때만 본인이 터미널에 인증합니다. 토큰이나 인증 파일을 대화창에 붙여 넣지 않습니다.

<a id="restore"></a>

## 2. Codex가 복원할 위치와 순서

[공식 환경](../competition/SETUP.md)의 Linux·NVIDIA GPU·Docker·NVIDIA Container Toolkit과 `git`, `uv`, `npm`, `zstd`, `tmux`, `flock`, `gh`, `ffmpeg`를 확인합니다. `TZ=Asia/Seoul date`, `nvidia-smi`, `docker ps`, `tmux ls`, `git worktree list`로 시간과 다른 작업을 먼저 확인합니다. 다운로드 임시 파일, 복원한 모델, Docker 이미지와 Python 환경을 모두 둘 공간이 필요합니다.

| 경로 | 역할 |
|---|---|
| `/home/shadeform/PhyRC_2027_phase1` | 고정된 복원 경로입니다. [런타임 준비 스크립트](../../participant/initial_experiment/restore_runtime.sh)가 일부 연구 코드를 12월 10일 상태로 되돌리면서 `participant/score_first`를 제거할 수 있습니다. 이 변경은 커밋하지 않습니다. |
| `/home/shadeform/phyrc-score` | 최신 `main`에서 분리한 작업 트리입니다. 새 실험과 분석은 여기서 하고, Python은 위 경로의 `.venv/bin/python`을 사용합니다. |
| `/data` | 모델·실행 환경과 비공개 기록의 고정 경로입니다. 최초 복원은 쓰기 가능한 빈 볼륨에서만 진행합니다. |

### 첫 복원 준비

새 서버의 깨끗한 `main` 복제본에서 아래 준비를 한 번만 합니다. 재접속했다면 기존 작업 트리와 환경을 확인한 뒤 누락된 단계만 이어갑니다.

```bash
cd /home/shadeform/PhyRC_2027_phase1
git worktree add -b cp3-next /home/shadeform/phyrc-score HEAD
uv venv --python 3.12.16 .venv
uv pip install --python .venv/bin/python 'huggingface-hub==2.5.0'
.venv/bin/hf auth login
```

### 비공개 스냅샷 복원

[고정 매니페스트](https://huggingface.co/datasets/leonayoon/phyrc-2027-phase1-private-backup/blob/79d03b2c15bfe0a64a95fa6a671185ef43246264/continuity/v1/snapshots/20261214-CP3-v8-handoff.json)는 별도 읽기 권한이 필요합니다. 12월 10일 기본 자료와 V8까지의 추가 기록을 한 번에 복원합니다. 기본 자료를 먼저 따로 복원할 필요가 없습니다. 보관 파일 1,481개는 총 54,013,795,049바이트입니다.

**서버 반납 전 복원 점검**　12월 14일 10:33 KST에 같은 서버의 빈 경로에서 복원했습니다. 객체 112개 중 이전에 검증한 44개는 캐시를 사용했고, 나머지 68개는 고정 리비전에서 읽었습니다. 전체 객체와 파일의 SHA-256을 대조했습니다. 복원한 A 번들 2개, 후보 ZIP 11개, 시행 18건의 결과와 영상 판독을 확인했습니다. 새 GPU 호스트에서의 이미지 설치와 실제 실행은 재개 시 확인합니다.

복원 후 `/data/phyrc-score/handoff-1214/index.json`에 추가 진단 18건의 결과·판독 경로와 후보 ZIP 11개의 SHA-256이 있습니다. 경로는 `/data` 기준입니다. 중복되는 π0.5와 하이브리드 모델 가중치는 각각 A 학습 번들과 후보 ZIP에 보관합니다. 로그인 정보, Codex 대화 기록과 개인 셸 설정은 포함하지 않습니다.

```bash
cd /home/shadeform/PhyRC_2027_phase1
.venv/bin/python -m participant.initial_experiment.continuity_snapshot restore \
  --snapshot 20261214-CP3-v8-handoff --revision 79d03b2c15bfe0a64a95fa6a671185ef43246264 \
  --dest /data --work /var/tmp/phyrc-restore-work
```

복원이 중단되면 실행 중인 복원 프로세스가 없는지 확인하고 **동일한 명령**으로 이어갑니다. 이미 `/data/restore-receipt.json`이 있으면 해당 기록부터 확인합니다. 다른 데이터가 있다면 지우지 말고 복원 대상을 확인합니다.

<a id="verify"></a>

## 3. 원본·실행 환경·V8 검증

[이전 데이터 수집 자료](../ARCHIVE.md#고정-백업)는 각각의 보관 시점과 권한이 다릅니다. 이 스냅샷은 CP3 실험을 이어가기 위한 자료입니다.

**복원 위치에서** 영수증의 리비전과 매니페스트 해시를 확인합니다. [복원기](../../participant/initial_experiment/continuity_snapshot.py)는 원격 객체와 개별 파일 해시를 검사합니다.

```bash
cd /home/shadeform/PhyRC_2027_phase1
.venv/bin/python - <<'PY'
import json
from pathlib import Path
r = json.loads(Path("/data/restore-receipt.json").read_bytes())
assert r["snapshot"] == "20261214-CP3-v8-handoff"
assert r["revision"] == "79d03b2c15bfe0a64a95fa6a671185ef43246264"
assert r["manifest_sha256"] == "d58bf81440a4705f53367a47173849c4354b787764e2d336838765c0fe059d4b"
assert r["readback_objects"] == r["objects"] == 112
assert r["files"] == 1481
print(r["files"], "files verified")
PY
```

영수증 확인 후 **새 호스트에서만** 다음 단계로 갑니다. `preflight`의 `missing`은 빈 배열이어야 합니다. `status`에 나오는 개발 판독 6건과 정식 A·B 각 0건은 12월 10일의 대기열 기록입니다. **`clean_host launch`는 실행하지 않습니다.** 구 대기열과 자동 게시 일정이 시작됩니다.

```bash
cd /home/shadeform/PhyRC_2027_phase1
bash participant/initial_experiment/restore_runtime.sh
.venv/bin/python -m participant.initial_experiment.clean_host status
.venv/bin/python -m participant.initial_experiment.clean_host preflight
```

**별도 작업 트리에서** 두 학습 번들, 후보 ZIP 11개와 진단 18건의 원본을 대조하고 V8 점수와 독립 판독을 확인합니다. 아래 검증은 시뮬레이션이나 모델 호출을 시작하지 않습니다.

```bash
cd /home/shadeform/phyrc-score
PY=/home/shadeform/PhyRC_2027_phase1/.venv/bin/python
"$PY" - <<'PY'
from pathlib import Path
from participant.score_first import pilot, series
from participant.score_first.check_zip import digest, read

for model in ("pi05", "smol"):
    report = read(Path(f"docs/initial-experiment/media/A-{model}-training.json"))
    assert digest(Path(f"/data/phyrc-initial/bundle-A-{model}.zip")) == report["bundle_sha256"]

root = Path("/data")
base = root / "phyrc-score"
index = read(base / "handoff-1214/index.json")
assert len(index["zip_sha256"]) == 11
for name, sha in index["zip_sha256"].items():
    assert digest(base / "candidates" / f"{name}.zip") == sha
assert len(index["records"]) == len({item["run"] for item in index["records"]}) == 18
for item in index["records"]:
    result, = (root / item["path"] / "result/episodes").glob("*/result.json")
    assert digest(result) == item["result_sha256"]
    packet, = (root / item["review"]).glob("packets/*/review.json")
    assert read(packet)["decision"]["verdict"] == item["verdict"]

row = read(base / "diagnostics/follow-1214/direct-v8-s18207.json")
run = pilot.SECONDARY / "output/score-first/dev18207_3fe9e0bc746f"
bundle = series.fingerprint(base / "candidates/direct-v8")
assert bundle["zip_sha256"] == "9e456cfab73e6c4878cae37dacbbfc23a78669baa527952d0727fb438c195dd2"
assert series.measure(run, 18207, bundle) == row
review = read(run / "independent.json")
assert review["run"] == row["run"] == run.name
assert review["result_sha256"] == row["result_sha256"] == "00a7a800b0f89350068e0a72cbf03dc52a2f4fb56a6ce1370e1e667470dffbcb"
assert review["log_sha256"] == digest(run / "sim.log")
assert review["launch_sha256"] == digest(run / "launch.json")
print(row["points"], row["sleeve"], review["decision"]["verdict"])
PY
```

기대값은 `5.0 False occluded`입니다. [당시 제어 코드](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/tree/b2c025ba6964f2236aefcad6682b3fa9df05568c/participant/score_first)의 `follow-r0`가 V8입니다. 원본·해시·판독이 다르면 원인을 확인한 뒤 재개합니다.

<details>
<summary>새 제어기를 수정하기 전 CPU 검사 70개 다시 실행하기</summary>

`hands.py`의 SciPy 의존성이 있어 기존 런타임과 별개로 임시 Python 환경을 만듭니다. V8 기준 70개 검사가 통과했습니다. 이 검사는 GPU 시뮬레이션을 실행하지 않습니다.

```bash
cd /home/shadeform/phyrc-score
uv run --no-project --isolated --python 3.12.16 \
  --with 'numpy==2.5.5' --with 'scipy==1.18.1' --with 'h5py==3.16.0' \
  --with 'pillow==13.0.0' --with 'pytest==9.2.0' \
  python -m pytest -q -p no:cacheprovider tests/test_score_*.py \
  tests/test_hands.py tests/test_check_zip.py tests/test_astra63.py tests/test_trial63.py
```

</details>

<a id="first-run"></a>

## 4. 사용자 피드백을 반영한 다음 실험

관찰한 시각과 바꿀 조건, 비교할 기준, 중단 조건을 먼저 기록합니다. 첫 소매가 목표라면 배치 18207의 V6·V8을 기준으로 삼을 수 있습니다. 오른손이 보이거나 천이 팔을 덮은 모습만으로 통과를 확정할 수 없습니다. 첫 소매 득점과 독립 영상 판독을 따로 확인합니다. 다른 개발 배치 42·26385에서 재현되는지도 구분합니다.

<details>
<summary>새 후보가 준비되고 실험을 요청받았을 때만 사용하는 명령</summary>

[실행기](../../participant/score_first/pilot.py)는 시뮬레이터에만 시드를 전달합니다. 새 후보는 원본과 다른 이름으로 포장하고 ZIP을 푼 정책 디렉터리의 절대경로를 `CANDIDATE`로 지정합니다. 한 번에 한 시행만 실행합니다.

```bash
cd /home/shadeform/phyrc-score
PY=/home/shadeform/PhyRC_2027_phase1/.venv/bin/python
"$PY" -m participant.score_first.pilot --candidate "${CANDIDATE:?}" --seed 18207 --steps 1200
```

완료 후 실행기가 출력한 경로를 `RUN`으로 설정합니다. [독립 판독](../../participant/score_first/review.py)은 공식 평가를 마친 60초 영상에서 5초 간격의 13시점을 읽습니다. 이 명령에만 판독용 CLI 0.166.0을 적용합니다.

```bash
PATH="/data/phyrc-initial/actor/node_modules/.bin:$PATH" \
  "$PY" -m participant.score_first.review "${RUN:?}"
```

</details>

<a id="astra"></a>

참고로 GPT‑6.3 Astra의 T3 진단은 [별도 조작기](../../participant/score_first/trial63.py)에서 완료했습니다. 기존 `--model astra`는 6.2입니다. 호스트의 대화용 Codex와 정책·영상 판독의 실행 환경은 분리합니다. [이전 π0.5·Astra 진단 절차](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/1a70e031b9778556b897b94512d168f613d99a0e/docs/initial-experiment/score-first.ko.md#first-run)

<a id="candidate"></a>

## 5. 제출 후보를 고정한 뒤의 900초 평가

[정책 규격](../competition/POLICY.md#preparing-a-submission)과 [채점 규정](../competition/EVALUATION.md)을 확인합니다. [ZIP 검증기](../../participant/score_first/check_zip.py)는 공식 CP3 커밋 `2d949c3addc9c224342bf4b9cafbf164d4dcc4cb`에 후보를 풀고 원본 측정값을 다시 채점합니다. 새 후보를 개발하는 동안에는 보류 시드를 사용하지 않습니다.

<details>
<summary>검증할 ZIP과 새 경로가 정해진 뒤 단계별로 실행</summary>

`ZIP`은 검토한 후보의 절대경로, `CHECK`는 아직 없는 디렉터리의 절대경로입니다. 각 단계의 로그·유효성·점수·메모리를 확인한 뒤 같은 후보와 경로로 다음 단계에 들어갑니다.

```bash
cd /home/shadeform/phyrc-score
PY=/home/shadeform/PhyRC_2027_phase1/.venv/bin/python
"$PY" -m participant.score_first.check_zip smoke --zip "${ZIP:?}" --check "${CHECK:?}"
```

10초 실행이 유효하면 개발 시드 42로 900초를 평가합니다.

```bash
"$PY" -m participant.score_first.check_zip dev --check "${CHECK:?}"
```

후보를 고정하고 검증을 진행할 때 보류 시드 80131·92821에서 각각 900초를 평가합니다.

```bash
"$PY" -m participant.score_first.check_zip validation --check "${CHECK:?}"
```

</details>

개발 60초와 900초 평가를 분리하고 모든 시드의 원점수, 속도 점수, `success`, 유효성을 기록합니다. [공식 일정](https://emprise.cs.cornell.edu/phyrc/challenge-2027/#schedule)과 [Codabench](https://www.codabench.org/competitions/18366/) 공지는 실제 실행 시점에 다시 확인합니다. 사용자가 제출을 별도로 요청하기 전에는 업로드하지 않습니다.

<a id="handoff"></a>

## 6. 다음 인계에 남길 자료

- **공개 저장소**에는 검증한 코드와 테스트, 조건·실행 ID·SHA-256·점수·판독·시간을 담은 원장, 공개 가능한 영상만 남깁니다.
- **비공개 백업**에는 각 후보의 ZIP과 내용물, 시행 원본, 진단 기록과 독립 판독을 포함합니다. 이전 백업 스크립트의 기본 경로만으로는 새 결과가 빠질 수 있으므로 매니페스트에 실제 경로가 있는지 확인합니다.
- 빈 경로에 복원해 원본과 다시 대조하고 스냅샷 이름·고정 리비전·매니페스트 해시를 갱신합니다. 서버 종료는 사용자가 직접 진행합니다.
