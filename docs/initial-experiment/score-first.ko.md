# 클린 서버 · V9 복원 절차 기록

**[2026년 12월 16일 실험 종료 · 최종 제출 S02](final.ko.md)**

두 서버 모두 새 시연, 자동 재개, 추가 제출을 중단했다. 아래 계획과 재개 명령은 당시 기록이다. 사용자가 별도로 요청하기 전에는 실행하지 않는다.

[홈](../../README.md#restart) · [V9 계획](v9.ko.md) · [최신 시연](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html) · [실행 원장](score-first-log.ko.md#v9)

**V8 복원 → 다음 후보 구현·검사 → 18207에서 0초부터 실행 → 밑단 개방·한쪽씩 손목 진입 → 영상·판단 기록**

- V9.26 개발 18207에서 95.65초에 두 손목 지지 확인 후 V10을 54.35초 진행했다. V9.27은 왼손 진입 미확인. 42 재현과 18207의 손목 자세 재구성, 같은 저장점의 B·A 연습을 마쳤다. 26385 재현과 A 연습의 첫 후속 시연은 각각 개선 B안이다.
- 두 번째 서버의 [R14–17 비교](v9.ko.md#wrist-v2)는 18207에서 후보별로 90초 본시연과 60초 손목 연습을 병행한다. 후보와 복원 원본의 조합까지 확인한다.
- 재접속 시 실행 중인 작업과 원장 확인. 완료한 단계·게시된 실행 ID 중복 금지
- 사용자 추가 피드백 전까지 [GPT 직접 제어](v9.ko.md#operator)를 유지한다. 현재 서버에서 [독립 두 시연](v9.ko.md#parallel)을 병렬 실행한다. 문제가 없고 처리량 이득이 있으면 유지한다. 매 종료마다 분석과 영상·기록 갱신을 마치고 다음 실험을 결정해 이어간다.
- 복원만 요청받으면 [검증](#verify)에서 종료. 실험 재개 시 [원장](score-first-log.ko.md#v9)의 다음 미실행 후보·배치 조합부터 진행
- 구 A/B 대기열과 `clean_host launch` 사용 금지. 별도 손목 학습 실험은 검수한 18207 기록만 사용한다
- 새 서버 [R11의 성공 시연 자세 추출과 검증](v9.ko.md#policy-trajectory)은 18207의 V9.25·26에 한정한다. 기존 모델과 분할을 보존한다.. 보류 배치와 Codabench 접수는 분리한다. 두 번째 서버의 [독립 실행 정책 계획](v9.ko.md#offline-candidate) 참고

## GPT 사용 기준

- 새 GPT 버전이 나올 때까지 모든 새 요청과 하위 에이전트에 **`gpt-6.3-astra` · `ultra`** 적용. 다른 모델·추론 강도로 자동 전환 금지
- [V9.17부터 전 구간 직접 제어](v9.ko.md#operator). 0초부터 공개 RGB-D와 로봇 상태로 GPT가 모든 명령을 선택한다. 제어와 독립 판독을 분리한다. 미실행·불일치·중단 구간은 구별해 기록한다.
- V8 복원 트리의 이전 CLI와 모델은 과거 기록 확인용이다. 새 GPT 호출은 최신 작업 트리에서 실행한다. [교정 시연의 출처·검증](training.ko.md)과 [설치 절차](../codex-install.md)를 함께 확인한다.

## 1. 준비

- [Codex 설치·로그인·복제](../codex-install.md) · [공식 환경](../competition/SETUP.md) · [AGENTS.md](../../AGENTS.md)
- Linux · NVIDIA GPU · Docker · NVIDIA Container Toolkit · Git · uv · npm · zstd · tmux · flock · gh · ffmpeg
- 비공개 Hugging Face 읽기 권한. GitHub 게시 권한 확인. 토큰·개인 설정은 터미널에서만 사용

```bash
cd /home/shadeform/PhyRC_2027_phase1
TZ=Asia/Seoul date
git status --short --branch
git remote get-url origin
git worktree list
nvidia-smi
docker ps
tmux ls || true
pgrep -af 'continuity_snapshot|score_first[.]|initial_experiment[.]trial' || true
df -h /data /var/tmp
codex login status
```

<a id="browser"></a>

### 브라우저를 닫은 뒤 재접속

2026년 12월 15일 현재 서버에서 JupyterLab의 브라우저 연결이 끊겨도 서버 쪽 터미널이 유지된다. 터미널과 서버의 유휴 종료는 꺼져 있다. 시연과 사후 작업은 서버의 분리된 `tmux` 세션에서 실행된다. 다른 서버에서는 설정을 다시 확인한다.

1. JupyterLab의 **Running → Terminals**에서 기존 터미널을 연다. 이미 실행 중인 Codex나 실험을 중복 실행하지 않는다.
2. 진행 상태를 따로 보려면 새 터미널에서 `tmux ls`와 `docker ps`로 확인하고 실행 원장의 마지막 ID와 비교한다.
3. 기존 터미널에서 **Shut Down**이나 `exit`를 실행하면 진행을 관리하는 Codex가 종료될 수 있다. 현재 서버에서는 `tmux`도 `jupyter.service` 서비스 그룹에 속한다. Jupyter 서비스나 서버를 중지하거나 재시작하면 실행 중인 작업도 끊길 수 있다.

<a id="restore"></a>

## 2. V8 고정 백업 복원

| 위치 | 용도 |
|---|---|
| `/home/shadeform/PhyRC_2027_phase1` | 복원 전용. 런타임 설치 중 연구 코드가 과거 버전으로 바뀜. 이 변경은 커밋 금지 |
| `/home/shadeform/phyrc-score` | 최신 main에서 분리한 V9 개발·검증용 작업 트리 |
| `/data` | 최초 복원은 쓰기 가능한 빈 볼륨. 백업 54.0 GB와 Docker·임시 파일 공간 확보 |

**① 새 서버 최초 1회** · 복원 스크립트보다 먼저 작업 트리 분리

```bash
(
  set -euo pipefail
  cd /home/shadeform/PhyRC_2027_phase1
  git fetch origin main
  git worktree add -b cp3-v9 /home/shadeform/phyrc-score origin/main
  npm install --prefix /home/shadeform/phyrc-score/.runtime/codex-0.177.4 --ignore-scripts @openai/codex@0.177.4
  /home/shadeform/phyrc-score/.runtime/codex-0.177.4/node_modules/.bin/codex --version
  uv venv --python 3.12.16 .venv
  uv pip install --python .venv/bin/python 'huggingface-hub==2.5.0'
  .venv/bin/hf auth whoami || .venv/bin/hf auth login
)
```

**② [고정 매니페스트](https://huggingface.co/datasets/leonayoon/phyrc-2027-phase1-private-backup/blob/79d03b2c15bfe0a64a95fa6a671185ef43246264/continuity/v1/snapshots/20261214-CP3-v8-handoff.json) 복원** · 기존 `/data/restore-receipt.json`이 있으면 먼저 [검증](#verify)

```bash
cd /home/shadeform/PhyRC_2027_phase1
.venv/bin/python -m participant.initial_experiment.continuity_snapshot restore \
  --snapshot 20261214-CP3-v8-handoff --revision 79d03b2c15bfe0a64a95fa6a671185ef43246264 \
  --dest /data --work /var/tmp/phyrc-restore-work
```

- 중단 후 실행 중인 복원 프로세스가 없으면 동일 명령으로 재개
- 다른 데이터가 있으면 삭제·덮어쓰기 금지. 경로와 기존 영수증부터 확인
- CP3 개발 백업에 포함되지 않은 [직접 조작 원본](../first-submission/data.ko.md#studio)은 별도 확인

<a id="verify"></a>

## 3. 검증

| 순서 | 통과 기준 |
|---|---|
| 영수증 | 고정 리비전과 매니페스트 SHA-256 일치 · 객체 112개 · 파일 1,481개 |
| 실행 환경 | `preflight` 결과 `missing`이 빈 배열 |
| 개발 기록 | 학습 번들 2개 · 후보 ZIP 11개 · 실행 및 판독 18건 |
| V8 | `5.0 False occluded` · 픽업 5점 · 첫 소매 0점 · 양손 가림 |

<details>
<summary>① 영수증 · 해시 확인</summary>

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

</details>

**② 새 호스트에서 런타임 준비** · [설치 스크립트](../../participant/initial_experiment/restore_runtime.sh) · 기존 호스트는 준비 상태부터 확인

```bash
cd /home/shadeform/PhyRC_2027_phase1
bash participant/initial_experiment/restore_runtime.sh
.venv/bin/python -m participant.initial_experiment.clean_host status
.venv/bin/python -m participant.initial_experiment.clean_host preflight
```

- `status`의 개발 6건·정식 A/B 각 0건은 12월 10일 기록
- V8까지의 원본 색인은 `/data/phyrc-score/handoff-1214/index.json`

<details>
<summary>③ V9 작업 트리에서 번들·ZIP·시행·독립 판독 대조</summary>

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

</details>


### V9 증분 복원

V8 고정본 검증 후 아래의 각 증분을 서로 다른 빈 경로에 복원한다. 전체 복원 포인터는 변경하지 않는다. 표의 리비전과 매니페스트 SHA-256, 파일 수를 영수증과 대조하고 기존 실행과 후보 경로를 덮어쓰지 않는다.

```bash
cd /home/shadeform/phyrc-score
PY=/home/shadeform/PhyRC_2027_phase1/.venv/bin/python
"$PY" -m participant.initial_experiment.continuity restore \
  --repo leonayoon/phyrc-2027-phase1-private-backup --snapshot "${TAG:?}" --revision "${REV:?}" \
  --dest "/var/tmp/$TAG/files" --receipt "/var/tmp/$TAG/receipt.json"
```

| 스냅샷 | 리비전 | 매니페스트 SHA-256 | 파일 수 |
|---|---|---|---:|
| `20261214-CP3-v9-01` | `0d6d3dfcade4aac33907478ede8987f13bf21959` | `d46ecce686278209544e482817a2a924b32e3d3ced90d88942432b8f8ba2c726` | 321 |

<a id="first-run"></a>
| `20261214-CP3-v9-02` | `171049f19409ea2db9df2b644ad47864b1864170` | `a97183705ba9d234ff363f90a68092c86c2019473736264d75a7c8518fdcd9bb` | 321 |
| `20261214-CP3-v9-03` | `1059e29040b48e60c33c2f73b2d6472aa62103f0` | `6b36732ab82eff3151635d5715e1dae93841e1885fe858b668e1b48ac7288294` | 321 |
| `20261214-CP3-v9-04` | `4e947e71ea35d3e5950b2fc8e91612c1f829185d` | `e069e51bb5348b5afe2e00d731202e1119e4ef35450c886bdfd35b8cbb2cb04a` | 322 |
| `20261214-CP3-v9-05` | `be7969835a1dc22aec51e05f8bdc0b3c24f1a256` | `6284e6894a5a4ed3af2e7c7b06f48f725297dccdabc2bc793950ac31994b3e00` | 322 |
| `20261214-CP3-v9-06` | `990b8e2d3d78e938b87bd67f64b2cb7b53169261` | `90d687e7f8bda70685d3d22a250c1fceb97c0dbd1b4672016fa4edd0b94e1068` | 322 |
| `20261214-CP3-v9-07` | `1618116d63640824ebfae9ca27b550b13a05790b` | `1fea4201a0dc725dc34531b01b69a33d97cdeae2fda71ef1069cc39c40ecc9ba` | 474 |
| `20261214-CP3-v9-08` | `3744800a318bdbed8e3455a831fd687a1d7f36c7` | `5e3fe13c301a8ed8cee667ace12d319dce4a8ebb9c3515ee582418566a2db330` | 474 |
| `20261214-CP3-v9-09` | `adcf457bf40e14e358240290bd9f5f2aa87c3e8e` | `e5442a6473184842d06c575a29617ad20f0610af67cf30374c1251aa5afca018` | 475 |
| `20261214-CP3-v9-10` | `db73bf6b80b0a8fdef7b0b4ca673f7c9a63c7bef` | `b1eb6372f59b77a9890ba11af653928459c0584d12646a72eae39c40a526b609` | 475 |
| `20261214-CP3-v9-11` | `8bfd01ac2300a5d297ece5c75340c62bf606c242` | `c3c40a55a84fab1f4058634f14265a00c37f418a45e271e8309a041d75972e1f` | 477 |
| `20261214-CP3-v9-12` | `405c9ecb1603e15156f01a7dc9500d8bbef46d75` | `f99c278b1cfa3726badb41855fc945a43d634a3449b8c94db3d7d065830aee19` | 475 |
| `20261214-CP3-v9-13` | `50e9486c7b80eb1e2134f1fa3eb643afc7997007` | `632d9d68c0d24e645206dfdd3950c87c172c16bf5e41c311c97f5aa264f388a5` | 476 |
| `20261214-CP3-v9-14` | `3de3a7dd6f4bfe95cc26376f0d42eb403af2bf9d` | `7516c83ab96b0983a8a46f757a44511871a71302c9471dd75f8d502a8d9ab639` | 476 |
| `20261214-CP3-v9-15` | `746e4262d60ab0016200e96c18bdd7f1cf5d8d80` | `f83d088b0adb9fb478511453e08367ca1a144f0fc273428f4776bad28cc34374` | 476 |
| `20261214-CP3-v9-16` | `2a5480976fb07f4ee892ce56c9b4a3b1a8c4b0a7` | `d76218d3c883bcbc0279866504fed57d1bd14798a226683c4cb02e92f1ef1393` | 477 |
| `20261214-CP3-v9-17` | `39298dd4f43e5045e300383dbb068d2fd2ead824` | `fea0805b88741300cc08efc113aca2049360351494eb637aeca8f802ff5ef484` | 475 |
| `20261214-CP3-v9-18` | `b353802dc8e64af6040be509054a5903e507c9c6` | `b88674939ba45bca8c5b341f32ca8e12fc1603dce0de15ef05b5121195891b0f` | 475 |
| `20261215-CP3-v9-19` | `04babc76e99d391b008f9707a36ffa7193ac745f` | `bc4883febe330d2049268f31c8ca906f3e84704a598c8c5b8ee6648ddf67e9e5` | 475 |
| `20261215-CP3-v9-19-s42` | `237cbc11985eb31d4056e7d414b49bb385ad673e` | `2538b715dc21a146b523cb655bad72df7465efeb9df850f3edfea7f6088e04a6` | 475 |
| `20261215-CP3-v9-19-s26385` | `97d04068084c04e1183b97a892ff3a04d4793542` | `f07de0c7c6847c45bb8b5e2ddef096f3fc11e8843bb29718e8dafba7415df1fb` | 475 |
| `20261215-CP3-v9-20` | `51605953ad89aff3ca8f803fb24d02a5a7fe32c1` | `a7608f673637516b4deeb4fc08f619a8048f37f34ef0eaaf8b1af577af02c0b6` | 475 |
| `20261215-CP3-v9-21` | `35f1802f58968467b7644c6798629348a8b96091` | `cbd4d6b4a185c8f7c96ad0608c875bc857a6418444e89c7cc09321bd2146f740` | 625 |
| `20261215-CP3-v9-22` | `cd46b57c1b189b26af36770afd16f257ab6bbf60` | `71ac89cb92297696cdfea01660ab31312e106b181266208334f668eccf4ba238` | 625 |
| `20261215-CP3-v9-23` | `1c042d523eb70742f6f983d8df8f3490975a5107` | `fd3045d3800b60dffb91d847dff5a98b2a709ef90541bd5034335e112f862626` | 625 |
| `20261215-CP3-v9-24` | `420467594d2986e27c277193538fb8c7c95a7219` | `e01dca1573dede6997e65458b9280116b694d86b65504f51b0521ce6ff8b89db` | 625 |
| `20261215-CP3-v9-25` | `8cb59c6d184cb15f618f4c6526429d55183bf280` | `2e6368f092d057be7494588c5841f9f1b4b418bacdb464593990f9d96266f323` | 625 |
| `20261215-CP3-v9-25-s42` | `bd9f4186056a54dea6471dbc7b3682d689f6af24` | `761b6006c2e85af442653106be8007f5ebb0f3e7e5a14ba6be9e97bef8c8c0dc` | 625 |
| `20261215-CP3-v9-25-s26385` | `1bae28a096f63111bf46ebfd935bafda0408ee0b` | `4ee6dac9f1da756d558bb403ee4b7372518fee0924b594cc45f280dc9731efab` | 625 |
| `20261215-CP3-v9-27` | `3e560a477e86faea618e329038bdb4f92a79dfe0` | `b77e9ace72d98be20ca1a733191aea4ea54d4a3ddbdcf5419747c48280406787` | 775 |
| `20261215-CP3-v9-26` | `9bfc53bc77599b75e5742b1ece772194ba4cd538` | `3e240f29021f04c8bcfea934aa4d36064c60563340a92c4ad83951206bf5f055` | 775 |

## 4. V9.01 첫 실행 준비

**목표**　한쪽 밑단 들기 → 반대쪽 끝 파지 → 필요 시 회전 → V넥 아래 방향과 벌어진 두 줄 확인

| 순서 | 파일 | 구현·검사 |
|---|---|---|
| 1 | [장면과 판정표](v9.ko.md) | 직접 조작 후반부와 공식 데모 확인. V6 두 줄 동반 통과는 실패, V8 가림은 보류 |
| 2 | [policy.py](../../participant/score_first/policy.py) · [transfer.py](../../participant/score_first/transfer.py) | 초기 파지부터 변경. `ENTRY_MODES`에 새 모드 `v9-hem` 추가. 기존 `follow-r0`는 V8 |
| 3 | [hands.py](../../participant/score_first/hands.py) · [진입 판독](../../participant/collection/atlas_garment_entry.py) | 밑단과 V넥 구별. 두 시점 RGB-D·유효 깊이·시간 순서·손목별 상태 추적 |
| 4 | [기록기](../../participant/table_pickup_pilot/eval_isaac.py) | 기존 5 Hz RGB 영상 유지. 손 접근 전후에 공개 RGB-D·행동 동기 기록 추가 |
| 5 | [package.py](../../participant/score_first/package.py) | 새 모듈 포함. `transfer.py` → `policy.py`, 기존 `policy.py` → `pickup.py` 매핑 확인 |
| 6 | [pilot.py](../../participant/score_first/pilot.py) · [영상 등록](v9.ko.md#publish) | 종료 후 공개용 영상 생성·검증·등록 연결. 실패·중복·네트워크 중단 시험 |

- **CPU 검사**　기존 V8 회귀 검사 + `tests/test_score_*.py`에 V9 뒤집기·두 줄 동반 통과·가림·이탈·유지·포장 테스트
- **개발 기준**　V9.01–06은 60초. V9.07–20은 90초. [V9.21–25](v9.ko.md#extended)는 120초, [V9.26·27](v9.ko.md#pair150)은 150초 · 20 Hz · 3,000행동. 개발 18207에서 0초부터 실행한다. V9.22·23부터 서로 다른 후보를 병렬 실행하고 성공 후보는 개발 42·26385에서 병렬 재현. 시연 후 [판단 근거와 다음 조건](v9.ko.md#decision) 기록
- **포장과 실행**　V9.17–20은 `--entry v9-operator`와 `--steps 1800`을 사용했다. V9.21–25는 2,400틱이었다. V9.26·27은 `--entry v9-operator --operator-steps 3000`과 각각 `--operator-plan pocket`, `--operator-plan slack`으로 포장하고 `--steps 3000`으로 실행한다. 실행 전에 [모델 지침](../../participant/score_first/operator_context.md)과 전용 CLI를 확인하고 저장 관측으로 명령 형식과 모델 출처를 검증한다. V9.22 이후 [후보 지침·병렬 실행·통합 게시 방법](v9.ko.md#parallel)을 확인한다. 아래의 60초 예시는 보관용이다.
- **재시도**　실행 번호와 경로 분리. 표시명 `V9.01`, 파일명 `direct-v9-01` 형식 사용

```bash
cd /home/shadeform/phyrc-score
uv run --no-project --isolated --python 3.12.16 \
  --with 'numpy==2.5.5' --with 'scipy==1.18.1' --with 'h5py==3.16.0' \
  --with 'pillow==13.0.0' --with 'pytest==9.2.0' \
  python -m pytest -q -p no:cacheprovider tests/test_score_*.py \
  tests/test_hands.py tests/test_check_zip.py tests/test_astra63.py tests/test_trial63.py
```

<details>
<summary>V9.01 당시 후보 포장 및 실행 · 이미 실행한 번호 사용 금지</summary>

- 실행 전 작업 트리에서 검증한 코드 커밋. 기존 후보·실행 원본 보존
- 새 모드가 없거나 같은 이름의 후보가 있으면 포장 중단. 재접속 시 기존 실행 상태 확인

```bash
(
  set -euo pipefail
  cd /home/shadeform/phyrc-score
  PY=/home/shadeform/PhyRC_2027_phase1/.venv/bin/python
  CANDIDATE=/data/phyrc-score/candidates/direct-v9-01
  "$PY" -m participant.score_first.package --help | grep -F 'v9-hem'
  test ! -e "$CANDIDATE"
  test ! -e "$CANDIDATE.zip"
  "$PY" -m participant.score_first.package "$CANDIDATE.zip" --entry v9-hem
  "$PY" -m zipfile -e "$CANDIDATE.zip" "$CANDIDATE"
  "$PY" - "$CANDIDATE" <<'PY'
from pathlib import Path
import sys
from participant.score_first.series import fingerprint
path = Path(sys.argv[1])
assert (path / "entry.txt").read_text().strip() == "v9-hem"
print(fingerprint(path))
PY
  "$PY" -m participant.score_first.pilot --candidate "$CANDIDATE" --seed 18207 --steps 1200
)
```

- `pilot` 첫 출력 경로에서 `launch.json`, `sim.log`, `quantitative.json`, `resources.json` 확인
- 결과 위치　`/data/phyrc-cp3-secondary/output/score-first/<run-id>/`
- 정상 종료 기준　1,200행동 · 평가 표본 1,201개 · JPG 301장 · 영상 재생 검증

</details>

<a id="astra"></a>

## 5. 종료 후 판독과 다음 시행

- 직접 제어 실행은 [시연 시간과 서버 사용량](capacity.ko.md)도 기록한다. 전체 시연과 실제 계측한 구간을 구분하고, 상세 표본과 분석 파일을 비공개 증분 백업에 포함한다.

1. [영상·썸네일·목록 게시](v9.ko.md#publish) → 원격 링크 확인. GPT 판독을 기다리지 않고 공개 영상부터 등록
2. [손목별 판정](v9.ko.md#wrist) → 손 접근 전후와 반대편 이동 중 연속 관측 검토. 가림은 보류
3. [원장](score-first-log.ko.md#v9)에 결과와 다음에 바꿀 조건 한 가지 기록
4. 밑단 개방 확인 후 첫 손목 → 반대 손목 → 동시 유지. 성공한 후보를 42·26385에서 재현

- [독립 표본 판독](../../participant/score_first/review.py)　GPT‑6.3 Astra Ultra · 5초 간격 13장. 손목 진입 확정에 단독 사용 금지
- [GPT‑6.3 참고 구현](../../participant/score_first/trial63.py)　기존 T3 전용. V9 연속 판독은 별도 구현하고 실제 모델·관측 시각 기록

<details>
<summary>기존 판독과 비교할 때만 · RUN은 실제 완료된 60초 실행의 절대경로</summary>

```bash
cd /home/shadeform/phyrc-score
PY=/home/shadeform/PhyRC_2027_phase1/.venv/bin/python
PATH="$PWD/.runtime/codex-0.177.4/node_modules/.bin:$PATH" \
  "$PY" -m participant.score_first.review "${RUN:?}"
```

</details>

<a id="handoff"></a>

### 손목 자세 재구성과 재검사

[개발 18207의 손목 연습](v9.ko.md#history)은 일반 V9 시연과 다른 실행이다. 아래 명령은 종료된 원본 또는 같은 트리의 검증된 저장점을 읽어 입력만 확인한다. 실제 시작 전에는 두 트리의 기존 실행과 예약을 먼저 대조한다. 한 원본의 재구성은 한 번, 저장점별 각 전략도 한 번만 허용한다.

```bash
python -m participant.score_first.wrist_branch --official "$LANE" --peer-official "$PEER" --source "$CLOSED_18207" --check-only
python -m participant.score_first.wrist_branch --official "$LANE" --peer-official "$PEER" --capture "$VERIFIED_START" --variant cuff --check-only
python -m participant.score_first.wrist_branch --official "$LANE" --peer-official "$PEER" --capture "$VERIFIED_START" --variant alternate --check-only
```

[B 먼저, A 비교](v9.ko.md#cuff-first) 순서로 진행한다. 두 전략은 같은 저장점에서 별도로 복원한다. 예약이 있으면 새로 시작하지 않는다. 실행은 입력 검사 후 `--check-only`를 뺀 명령으로 시작한다. 저장점이 없거나 복원이 불안정하면 다른 원본을 검토한다. 종료 후 `python -m participant.score_first.wrist_publish "$BRANCH_RUN"`으로 채점 없는 영상을 준비한다. 저장점 파일은 해당 장비에서만 보관하고 원본 동작과 공개 관측, 판정 기록으로 재구성 경로를 남긴다.

## 6. 다음 서버에 남길 항목

- **공개**　코드·테스트·검증된 영상·단계별 결과·실행 ID·점수·시간·해시
- **비공개**　후보 ZIP과 내용물·원본·동기화된 관측·독립 판독·복원 매니페스트
- **검증**　새 경로 포함 여부 확인 → 빈 위치에 복원 → SHA-256 대조 → 새 스냅샷·리비전·해시 기록
- **재개**　README·AGENTS·인계서에 마지막 완료 단계·남은 판독·다음 동작 갱신. 서버 종료는 사용자 직접 진행

<a id="candidate"></a>

<details>
<summary>후속 제출 후보 검증 · V9 개발 중 실행 제외</summary>

- [공식 CP3](../competition/POLICY.md#preparing-a-submission) · [검증기](../../participant/score_first/check_zip.py) · [채점](../competition/EVALUATION.md)
- `ZIP`은 고정한 후보의 절대경로, `CHECK`는 존재하지 않는 새 경로
- 동일 ZIP으로 각 단계의 로그·유효성·점수·메모리 확인 후 다음 단계 진행

**10초 로드 검사**

```bash
cd /home/shadeform/phyrc-score
PY=/home/shadeform/PhyRC_2027_phase1/.venv/bin/python
"$PY" -m participant.score_first.check_zip smoke --zip "${ZIP:?}" --check "${CHECK:?}"
```

**개발 42 · 900초**

```bash
"$PY" -m participant.score_first.check_zip dev --check "${CHECK:?}"
```

**후보 고정 후 보류 80131·92821 · 각 900초**

```bash
"$PY" -m participant.score_first.check_zip validation --check "${CHECK:?}"
```

[주최 측 일정](https://emprise.cs.cornell.edu/phyrc/challenge-2027/#schedule) · [Codabench](https://www.codabench.org/competitions/18366/) · 별도 요청 전 업로드 금지

</details>
