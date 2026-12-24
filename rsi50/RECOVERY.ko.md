# 클린 서버 복원

[HF 복원 데이터](https://huggingface.co/datasets/leonayoon/phyrc-2027-rsi-recovery-20261224)　[실행 코드](README.ko.md)

2026-12-24. 총 104건 중 A024는 오류, A045와 B059는 사용자 요청으로 중단했다. 공식 제출 S02와 분리한 개발 기록이다.

| 백업 | 시연 | 검증 |
|---|---|---|
| [1차](https://huggingface.co/datasets/leonayoon/phyrc-2027-rsi-recovery-20261224/blob/main/manifest.json) | A001~A041, B001~B053 | 묶음 25개와 v31 실행본 |
| [추가 01](https://huggingface.co/datasets/leonayoon/phyrc-2027-rsi-recovery-20261224/blob/main/extra-01/manifest.json) | A042~A044, B054~B058 | RGB-D 8건, 물리 저장점 73개, v32~v36 |
| [추가 02](https://huggingface.co/datasets/leonayoon/phyrc-2027-rsi-recovery-20261224/blob/main/extra-02/manifest.json) | A045, B059 | v37 실행본, RGB-D 2건, 영상 2건, 물리 저장점 3개 |

| 시연 | 검증된 출발점 | 시연 내 저장점 | 다음 번호 |
|---|---|---|---|
| A045 | A042 163틱 | 28틱, 45틱에서 종료 | A046 |
| B059 | B056 307틱 | 20틱에서 종료 | B060 |

두 시연 모두 왼손목 쪽으로 오른쪽 집게를 옮기는 중에 중단했다. 물리 파일과 관측은 검증했으며 Ultra 심사는 남아 있다. 종료 지점의 지지와 재파지 성공은 미확정이다. 재개 시 검증된 양손 진입 이후 분기를 사용한다.

## 1. 준비

- [공식 환경](../docs/competition/SETUP.md)에 맞는 Ubuntu x86-64, NVIDIA 드라이버, Docker와 NVIDIA Container Toolkit
- Git, uv, zstd, ffmpeg와 libx264, ffprobe, flock, Codex CLI. 원 서버는 Python 3.12.16과 Codex CLI 0.179.0 사용
- 아래 명령은 새 서버의 `shadeform` 계정으로 저장소 최상위에서 같은 Bash 세션으로 실행
- HF 캐시, 압축 해제본, 실행용 사본과 Docker 임시 파일을 고려해 여유 공간 250GB 이상 권장

```bash
set -euo pipefail
umask 077
nvidia-smi
docker info >/dev/null
df -h /data /home "$(docker info --format '{{.DockerRootDir}}')"
D=/data/recovery24
export HF_HUB_CACHE=/data/recovery24-hub
uv venv --python 3.12.16 /data/recovery24-env
source /data/recovery24-env/bin/activate
uv pip install huggingface-hub==2.5.0
python -m rsi50.restore_first --dest "$D"
python -m rsi50.restore_extra --dest "$D"
python -m rsi50.restore_final --dest "$D"
python -m rsi50.restore_final --dest "$D" --check-only
```

공개 HF 저장소에서 세 묶음을 순서대로 읽는다. 1차는 빈 경로에 설치한다. 각 명령에 `--local`로 해당 묶음의 상위 디렉터리를 지정해도 된다. 인증 파일과 개인 세션은 백업에 포함하지 않는다.

- 마지막 복원은 1차 계획과 A045, B059에서 쓴 계획을 `handoff-20261224/`에 보관한다. 두 실행 경로에 `next.json`이 없어야 한다.
- `--check-only`는 사후 심사 전의 정지 상태를 검사한다. `recovery_check` 단독 명령은 1차 전용이다.
- 복원 경로는 보존하고 아래 실행용 사본에서만 심사와 재개를 진행한다.

## 2. 시뮬레이터

NVIDIA Isaac Sim 6.0.1은 공식 레지스트리에서 직접 받는다. 이용 조건과 레지스트리 접근을 확인한다. 공개된 변경 레이어와 조합하고 원래 이미지 ID를 검사한다. 기존 동명 태그가 다른 이미지를 가리키면 실행을 중단한다.

```bash
IMAGE=sha256:e29bb5bd2a8b9ea2cdda31597ae8bb1a03f79f599dc67b35c285079535a69051
if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    if docker image inspect phyrc-2027:isaac-6.0.1 >/dev/null 2>&1; then exit 1; fi
    python -m rsi50.recover_image --delta "$D/phyrc-image-delta.tar.gz" --pull --output "$D/phyrc-2027.tar"
    docker image load -i "$D/phyrc-2027.tar"
fi
test "$(docker image inspect --format '{{.Id}}' "$IMAGE")" = "$IMAGE"
```

## 3. 실행 경로

원본을 유지하고 실행 경로가 비어 있을 때만 복사한다. 공식 CP3 커밋 `2d949c3addc9c224342bf4b9cafbf164d4dcc4cb`에서 환경을 재생성한다. 두 환경의 Git 메타데이터와 출력 경로는 분리한다.

```bash
R=/home/shadeform/PhyRC-RSI-50-plan/ultra-ab-20261222/wrist-v16/refs
paths=(/data/phyrc-ultra-ab /data/phyrc-neckline "$R")
for p in "${paths[@]}"; do
    test -d "$D$p"
    if [[ -e "$p" || -L "$p" ]]; then echo "기존 경로 발견 $p" >&2; exit 1; fi
done
for p in "${paths[@]}"; do
    mkdir -p "$(dirname "$p")"
    cp -aT --no-preserve=ownership --no-clobber "$D$p" "$p"
done
python -m rsi50.prepare_cp3
uv venv --python 3.12.16 /data/phyrc-neckline/.venv
source /data/phyrc-neckline/.venv/bin/activate
uv pip install -r /data/phyrc-neckline/versions.txt
codex --version
codex login
codex login status
python -m rsi50.restore_final --dest / --check-only
cd /data/phyrc-ultra-ab/code-v37
export PHYRC_ULTRA_AB=1 PHYRC_WRIST_PLAN=08 PHYRC_STRATEGY=09 PYTHONPATH="$PWD"
python -B -m rsi50.ab_launch status
for lane in A B; do
    PHYRC_LANE="$lane" python -B - <<'PY'
from rsi50 import ab_launch, astra, common as c, entry05, runner
ab_launch.check()
astra.preflight()
job = c.job_id(45 if c.LANE == "A" else 59)
assert runner.needs_review(job, c.read(c.HOME / "web/archived.json"))
assert c.read(job / "launch.json")["reference"] == entry05.identity()
runner.validated(c.read(job / "start-plan.json")["source"])
print(c.LANE, "parent verified, review pending")
PY
done
```

## 4. 재개 승인 후

위 단계까지는 시뮬레이터와 모델을 실행하지 않는다. 기존 서버의 A/B, 갤러리 게시기와 학습기는 정지했다. 새 서버에서 같은 갤러리를 사용하려면 `hf auth login`으로 버킷 쓰기 권한을 준비한다.

### 사후 심사

먼저 아래 명령으로 중단된 두 건만 심사한다. 이 단계부터 모델 사용량이 발생한다. 새 실행 경로에 이전 서버의 `STOP`, `pid`, `now.json`을 복사하지 않는다.

```bash
test ! -e ../STOP && test ! -e ../parallel/STOP || exit 1
PHYRC_LANE=A python -B -m rsi50.review 45
PHYRC_LANE=B python -B -m rsi50.review 59
```

- A는 `../runs/000045`, B는 `../parallel/runs/000059`에서 `verified.json`의 `valid`와 `closed_valid`, `closed.json`의 `release`, `quarantine.json` 부재를 확인한다. 오류나 미승인 상태면 해당 분기를 보류한다.
- 새 `../next.json`과 `../parallel/next.json`에서 부모 저장점, 왼손목 쪽 재파지 목표와 실제 천 이동 검증 계획을 확인한다. 이전 시연 전용 지시는 자동 승계되지 않는다. 중단 지점을 임의로 승인하지 않는다.
- A046과 B060에서 복원 직후 관측을 부모와 대조한다. 양손 진입을 보존하고 왼쪽 걸림을 푼 뒤 양쪽 전완 이송을 검증한다.

### 실행

두 심사와 새 계획 확인을 마친 뒤 같은 셸에서 실행한다. 조작은 v37에서 한 환경씩 시작하고, 갤러리와 학습기는 기존 v31 실행본을 사용한다.

```bash
python -B -m rsi50.ab_launch start A
python -B -m rsi50.ab_launch start B
(cd ../code-v31 && PYTHONPATH="$PWD" python -B -m rsi50.ab_launch start web learning)
python -B -m rsi50.ab_launch status
```
