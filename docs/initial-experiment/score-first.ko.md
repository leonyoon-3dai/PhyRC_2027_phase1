# 클린 GPU 서버에서 CP3 실험 시작

[홈](../../README.md) / [판단 근거](review-1213.ko.md) / [첫 시행](#first-run) / [Astra 6.3](#astra) / [900초 평가](#candidate) / [인계](#handoff)

**12월 14일 진행 상황**　[시연부터 현재 제어와 제출 계획까지](from-demos-to-submission.ko.md) · [cp3-score 실행 원장](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/cp3-score/docs/initial-experiment/score-first-log.ko.md)

아래 절차는 12월 13일에 작성했다. π0.5 A의 T1, RGB-D 픽업·운반, Astra 6.3의 T3 진단은 완료했다. v3가 개발 배치 세 곳에서 픽업 5점을 얻었다. [v6·v7](from-demos-to-submission.ko.md#v6-v7)은 배치 18207에서 각 한 번씩 완료했다. 모두 픽업 5점, 첫 소매 0점이다. 다음 목표는 v6의 마지막 당김 이후 오른손 쪽부터 정렬해 첫 소매까지 누적 10점을 얻는 것이다. 재개 시 실행 중인 작업과 원장을 먼저 대조하고 완료한 실험은 재사용한다.

> https://github.com/leonyoon-3dai/PhyRC_2027_phase1 의 AGENTS.md와 클린 서버 시작 안내를 따라 실험을 첫 미완료 단계부터 진행해 주세요. 시간과 점수를 기록하고 제출 후보를 검증하되 업로드는 보류합니다.

## 1. 시작 지점

| 상황 | Codex가 할 일 |
| --- | --- |
| 클린 서버 | 먼저 [공식 설치 조건](../competition/SETUP.md)을 확인한다. Linux, NVIDIA GPU 한 장, Docker와 NVIDIA Container Toolkit을 기준으로 한다. 같은 문서 폴더의 기존 `clean-server.ko.md`에서 12월 10일 인계본의 복원과 환경 준비, `preflight`까지만 따른다. **이전 재개 문구와 `launch` 이후 명령은 사용하지 않는다.** |
| 재접속 | 진행 중인 컨테이너와 시행별 기록, 마지막 인계 내용을 먼저 확인한다. 복원이 끝났으면 반복하지 않는다. 도중에 중단됐으면 같은 복원 요청을 사용한다. 기존 파일이나 실행 중인 작업을 덮어쓰지 않는다. |
| 준비 자료가 부족함 | 검증할 수 없는 모델은 대기 처리한다. [공식 환경](../competition/SETUP.md)에서 공개 관측 기반 제어기와 패키지 검사를 먼저 준비한다. 누락된 자료와 영향을 받는 시행만 보고한다. |
| 마감 임박 | 새 학습과 추가 비교를 멈추고 이미 실행할 수 있는 한 후보의 [새 배치 검증](#candidate)을 우선한다. 마감 후에는 같은 절차로 연구 결과만 남긴다. |

**시간 기준**　`TZ=Asia/Seoul date`와 [공식 일정](https://emprise.cs.cornell.edu/phyrc/challenge-2027/#schedule), [Codabench](https://www.codabench.org/competitions/18366/) 공지를 대조한다. 2026-12-13 검토 기준 마감은 12월 15일 23:59 AoE, **12월 16일 20:59 KST**다. 내부 목표는 14일 접근 진단, 15일 픽업·소매 비교와 후보 고정, 16일 18:00 KST까지 검증과 사용자 검토다. 빌드와 재시도 시간을 남긴다. 900초는 시뮬레이션과 추론의 합이므로 실제 완료 시간은 짧은 시범 실행에서 따로 추정한다.

### 처음 확인할 항목

1. 실험 호스트 하나만 사용한다. CP3 마찰 0.5와 무작위 시작을 유지한다. 이전 A/B 60회, 예약 작업, 자동 게시, BC‑001 학습은 재개하지 않는다.
2. 준비 스크립트가 실험 코드 일부를 당시 버전으로 교체한다. 준비 스크립트는 별도 명령으로 실행한다. 이후 실제 `trial --help`를 확인하고 변경은 깨끗한 별도 작업 트리에 둔다. 기존 원본과 결과는 유지한다.
3. 아래 명령은 환경 준비 후 프로젝트 루트의 같은 Bash 세션에서 실행한다. 경로와 공식 커밋은 [기존 실행기](../../participant/initial_experiment/clean_host.py)의 설정을 쓴다. `status`는 구 대기열의 기록이다. 시작 기준은 개발 독립 판독 6건, 정식 A·B 각 0건이다. 수동 시행 이력은 별도로 확인한다.

```bash
set -euo pipefail
REPO=$(git rev-parse --show-toplevel)
cd "$REPO"
PY="$REPO/.venv/bin/python"
R=$("$PY" -c 'from participant.initial_experiment.clean_host import ROOT; print(ROOT)')
CP3=$("$PY" -c 'from participant.initial_experiment.clean_host import SECONDARY; print(SECONDARY)')
REV=$("$PY" -c 'from participant.initial_experiment.clean_host import CP3; print(CP3)')
"$PY" -m participant.initial_experiment.clean_host status
"$PY" -m participant.initial_experiment.clean_host preflight
test "$(git -C "$CP3" rev-parse HEAD)" = "$REV"
test -z "$(git -C "$CP3" status --porcelain --untracked-files=no)"
"$PY" -m participant.initial_experiment.trial --help
"$PY" -m participant.initial_experiment.measure_trial --help
for model in smol pi05; do
  base="$R/bundle-A-$model"
  test -s "$base/bundle.json"
  test -s "$base/policy.py"
  report="docs/initial-experiment/media/A-$model-training.json"
  hash=$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1]))["bundle_sha256"])' "$report")
  printf '%s  %s\n' "$hash" "$base.zip" | sha256sum -c -
done
```

`preflight`와 해시 검사가 실패하면 해당 원인을 확인한다. 구 실행 환경 점검은 6.3 지원 여부를 판별하지 않는다. 조작 모델만 사용할 수 없을 때는 공식 환경, 가중치와 이미지가 검증된 오프라인 정책 평가를 계속한다.

<a id="first-run"></a>

## 2. π0.5 개발 접근 시험 한 건

시드 42에서 새로 시작한다. `--bundle`에는 압축을 푼 폴더를 준다. 이 시험은 단계 지시가 있는 1,200행동, 시뮬레이션 60초다. GPU 한 장에서 한 번에 한 건만 진행한다.

```bash
cd "$REPO"
LOG=$(mktemp)
"$PY" -m participant.initial_experiment.trial \
  --official "$CP3" --condition A --model pi05 --stage 1 --seed 42 \
  --bundle "$R/bundle-A-pi05" --image phyrc-initial-pi05:cp3 |& tee "$LOG"
RUN=$(awk -v p="$CP3/output/initial-runs/initial_A_pi05_t1_s42_" 'index($0,p)==1 {print; exit}' "$LOG")
test -n "$RUN"
test -s "$RUN/launch.json"
"$PY" -m participant.initial_experiment.measure_trial "$RUN" --official "$CP3" \
  | tee "$RUN/quantitative.json"
```

`RUN`은 [실행기](../../participant/initial_experiment/trial.py)가 출력한 시행 폴더다. 출력 형식이 다르거나 연결이 끊기면 컨테이너와 `launch.json`에서 같은 ID를 찾는다. 완료된 경우 측정만 재개한다. [측정 코드](../../participant/initial_experiment/measure_trial.py)는 시간 경계와 기록을 검사한다.

| 확인 | 다음 작업 |
| --- | --- |
| `valid`, 행동 1,200개, 표본 1,201개, 카메라 301시점 | 손상·시작 자세 불일치는 무효로 분리한다. 정상 0점은 실패로 남긴다. |
| `first_in_reach_s`, `attached_grippers`, `simultaneous_hold.longest_s`, `official_raw_points` | 미도달·무부착이면 [기하 제어](review-1213.ko.md#strategy)로 이동한다. 접근했지만 잡지 못했거나 파지만 분리할 가치가 있으면 T2 한 건을 확인한다. |
| `inference_total_s`, `inference_p95_s`, 실제 경과시간과 GPU 피크 | 제출 후보의 시간·메모리 적합성을 검토한다. 60초의 단계 점수를 연속 착의 성적으로 쓰지 않는다. |

### 필요할 때만 T2 또는 T3 분리 진단

[시작 자세 표](start-states.json)의 `atlas_cp3_probes`에서 해당 과제·시드의 `eligible_development_start=true` 행을 고른다. 해당 `prefix_file` 또는 기존 완료 시행의 `prefix.npy` 중 `prefix_sha256`이 일치하는 파일의 절대경로를 `PREFIX`로 설정한다. T2는 18207/54, T3는 18207/155 또는 26385/200이다. 118·106전이는 한쪽만 잡혀 제외한다.

```bash
STAGE=2
SEED=18207
test -s "${PREFIX:?Select a matching start from start-states.json}"
"$PY" - "$STAGE" "$SEED" "$PREFIX" <<'PY'
import hashlib, json, sys
from pathlib import Path
stage, seed = map(int, sys.argv[1:3])
rows = json.loads(Path("docs/initial-experiment/start-states.json").read_bytes())["atlas_cp3_probes"]
row, = [r for r in rows if (r["task"],r["seed"]) == (stage,seed) and r["eligible_development_start"]]
if hashlib.sha256(Path(sys.argv[3]).read_bytes()).hexdigest() != row["prefix_sha256"]:
    raise SystemExit("Start action hash mismatch")
PY
"$PY" -m participant.initial_experiment.trial \
  --official "$CP3" --condition A --model pi05 --stage "$STAGE" --seed "$SEED" \
  --prefix "$PREFIX" --bundle "$R/bundle-A-pi05" --image phyrc-initial-pi05:cp3
```

T3를 선택하면 `STAGE=3`과 해당 `SEED`, `PREFIX`를 함께 바꾼다. `result/start-check.json`에서 시작 자세 통과를 확인하고 새 `RUN`에 위 `measure_trial`을 실행한다. [독립 영상 판독](evaluation.ko.md)까지 끝나야 기존 정의의 완료 건으로 센다. 점수 파일만으로 구 원장을 갱신하지 않는다.

## 3. 새 제어와 교정

[결과별 계획](review-1213.ko.md#strategy)에서 필요한 실험 하나를 선택한다. 기존 번들·공식 코드는 유지한다. 새 후보 폴더의 `policy.py`에 `load_policy(checkpoint, observation_space, action_space)`와 `reset()`을 지원하는 정책을 구현한다. 공개 RGB-D로 탐색, 접근, 파지, 시험 리프트, 재정렬을 확인한다. 먼저 기하 제어만으로 새 배치 픽업을 확인하고 소매 진입에 VLA를 결합한다. 한 시점에 제어원 하나만 행동을 낸다.

<a id="astra"></a>

### GPT‑6.3 Astra 호환성

**기존 `--model astra`는 6.2로 고정돼 있다.** Codex 세션을 변경해도 조작기가 자동 변경되지는 않는다. 아래 조건을 충족하기 전에는 6.3 결과를 기록하지 않는다. 제출용 정책은 외부 호출 없이 동작해야 한다.

1. [조작기](../../participant/initial_experiment/astra.py)와 [격리 실행기](../../participant/collection/codex_actor.py)에서 실제 사용할 수 있는 모델 ID, 추론 강도, CLI 버전, 허용 목록을 확인한다. 원본 6.2를 보존한 별도 실행 경로를 구현한다. 요청 설정과 실제 응답의 모델 확인 근거를 구분한다.
2. 공개 RGB 3장(overview, R0 wrist, R1 wrist)과 상태 32개로 첫 호출 후 같은 세션을 두 번 재개한다. `observation` 문자열, 유한한 `action` R0·R1 순 `float32 (2,9)` 범위 [-1,1], 정수 `steps` 1~20을 검사한다. 도구 호출, 시간 초과, 세션·모델 변경, 형식 오류면 행동을 적용하지 않는다.
3. 기존 [T3 지시](../../participant/initial_experiment/stage_instructions.json)와 검수 예시, 18207/155, 60초를 고정한다. 예시와 시작 행동 해시가 기존 T3 실행과 일치하는지 확인한다. 차이가 있으면 명시한다. 개선될 경우 26385/200에서 확인한다. 판독은 가능하면 독립 6.2 Sol Ultra를 유지한다.
4. [기존 집계기](../../participant/initial_experiment/score.py)의 `astra` 행과 구분한다. [훈련 계보](../../participant/initial_experiment/training_capture.py)와 [입력 검증](../../participant/initial_experiment/prepare_data.py)에도 고정 조건이 있다. 6.3 지원과 테스트를 분리해 추가한 뒤 [훈련 전용 배치의 교정](review-1213.ko.md#strategy)을 진행한다. 기존 원장의 완료 조건을 임의로 바꾸지 않는다.

<a id="candidate"></a>

## 4. 제출 후보의 새 배치 평가

[공식 CP3 정책 안내](https://github.com/rirolab/PhyRC_2027_Challenge/blob/2d949c3addc9c224342bf4b9cafbf164d4dcc4cb/docs/competition/POLICY.md#preparing-a-submission)대로 **ZIP 자체를 새 공식 checkout에서 해제하고 빌드**한다. 구간용 지시, 시작 행동, 고정 테이블, 외부 API가 없어야 한다. `policy.py`와 필요한 가중치는 ZIP 루트 기준으로 로드한다. 추가 의존성이 있으면 `Dockerfile`은 `FROM phyrc-2027:isaac-6.0.1`에서 시작한다. 최종 장비는 RTX 3090 24 GB다. 정책 메모리를 약 12 GB 안으로 맞추고, L40에서만 완주했으면 기록에 명시한다.

아래 기본값은 **비교용 SmolVLA A**다. 검증할 때는 `ZIP`을 선택한 로컬 후보의 절대경로로 바꾼다. 해시와 빌드 내용을 먼저 검토한다. 복원한 두 A 번들은 별도 `--checkpoint` 인자가 없다. 새 후보에 `checkpoint.*`가 있으면 주최 측 로드 규칙에 따라 아래 함수가 ZIP 루트의 해당 경로를 전달한다.

```bash
cd "$REPO"
ZIP="$R/bundle-A-smol.zip"
test -s "$ZIP"
sha256sum "$ZIP"
umask 0027
CHECK=$(mktemp -d "$HOME/phyrc-check-XXXXXXXX")
chmod g+rx "$CHECK"
ID=$(basename "$CHECK" | tr '[:upper:]' '[:lower:]')
git clone --no-checkout https://github.com/rirolab/PhyRC_2027_Challenge.git "$CHECK"
GIT_LFS_SKIP_SMUDGE=1 git -C "$CHECK" checkout --detach "$REV"
cd "$CHECK"
test "$(git rev-parse HEAD)" = "$REV"
test -z "$(git status --porcelain --untracked-files=no)"
if compgen -e | grep -E '^(STRETCH4_|HUMAN_|BOX_|ROBOT[12]?_|GARMENT_X_OFFSETS|PHYRC_IMAGE)'; then
  echo 'Use a clean shell without simulator overrides.' >&2
  exit 1
fi
./run.sh prepare
"$PY" -m zipfile -e "$ZIP" participant
test -s participant/policy.py
chmod -R g+rX participant
IMAGE=phyrc-2027:isaac-6.0.1
if [[ -f participant/Dockerfile ]]; then
  IMAGE="$ID:cp3"
  docker build -t "$IMAGE" participant
fi
docker image inspect "$IMAGE" --format '{{.Id}}'
phyrc_check_zip() {
  local budget=$1
  local label=$2
  shift 2
  local -a extra=()
  local f
  for f in participant/checkpoint.*; do
    if [[ -f "$f" ]]; then
      if (( ${#extra[@]} )); then return 2; fi
      extra=(--checkpoint "/project/$f")
    fi
  done
  PHYRC_IMAGE="$IMAGE" ./run.sh python /scripts/evaluate_policy.py \
    --policy /project/participant/policy.py "${extra[@]}" --seeds "$@" --seconds "$budget" \
    --output "/output/evaluation/$label"
}
phyrc_check_zip 10 smoke 42
```

짧은 검사는 로드·호출·메모리 오류를 찾는 용도다. 정상 종료와 유효한 결과를 확인한 뒤 **같은 이미지와 파일**을 사용한다.

```bash
cd "$CHECK"
phyrc_check_zip 900 dev 42
find output/evaluation/dev -name scores.json -o -name result.json
```

시간이 있고 후보가 고정됐으면 같은 셸에서 `phyrc_check_zip 900 validation 80131 92821`로 새 배치 검증을 진행한다. 이 두 시드는 내부 보류 배치다. 한 번의 공식 명령 안에서 각 시드를 초기화하고 각자 900초(시뮬레이션 + 정책 추론)를 쓴다. 이전 시행을 반복하지 않도록 결과를 먼저 확인한다.

- `output/evaluation/<이름>/summary_*/scores.json`의 `submissions[0].episodes`와 `episodes/*/result.json`을 대조한다. `valid`, `result.raw_points`, `score_items`, `score_status`, `success`, points/s를 따로 남긴다. `measurements.json`도 보존한다.
- [CP3 평가 규정](https://github.com/rirolab/PhyRC_2027_Challenge/blob/2d949c3addc9c224342bf4b9cafbf164d4dcc4cb/docs/competition/EVALUATION.md#ranking)과 정책 안내에 따라 최종 숨은 세 배치의 **픽업 포함 평균 원점수**가 우선이고 points/s는 동점 기준이다. 콘솔 `FINAL SCORE`는 속도 지표다. 실패 시드를 빼지 않는다. 잘못된 기록은 원인과 함께 무효로 표시한다. 50점과 `success=true`도 구분한다.
- 가장 최근 승인본이 평가된다. 새 후보가 검증되지 않았으면 기존 접수본을 유지한다. ZIP 경로·SHA-256, 시드별 점수와 실패, 메모리·실행 시간, 교체 권고만 사용자에게 보고한다. **명시적 제출 요청 전에는 업로드하지 않는다.**

<a id="handoff"></a>

## 5. 다음 서버로 넘길 기록

매 시행 직후 고유 ID별로 아래를 기록한다. 기존 원장과 공개 자료를 덮어쓰지 않는다.

- **조건**　KST 시각, 코드와 이미지 버전, 모델과 강도, 개발·보류·훈련 구분, 시드, 시작 자세, 번들·지시·예시 해시, 바꾼 변수 한 가지.
- **결과**　유효성, 항목별 점수와 성공, 두 집게 동시 유지, 소매 통과, 가림, 독립 판독 여부, 첫 실패 시점, 추론 합계·실시간·GPU 피크.
- **인계**　유지·폐기 근거, 마지막으로 확인한 산출물, 미완료 사유와 **다음 실행 명령 한 줄**. 새 후보와 출력이 기존 보존 범위에 자동 포함된다고 가정하지 않는다. 반납 전 선별 자료의 보존과 복구 가능 여부를 확인한다. 원본 데이터, 세션 정보와 인증 자료는 공개 Git에 올리지 않는다.
