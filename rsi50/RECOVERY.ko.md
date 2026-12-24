# 클린 서버 복원

[HF 1차 백업](https://huggingface.co/datasets/leonayoon/phyrc-2027-rsi-recovery-20261224)　[실행 코드](README.ko.md)

2026-12-24. A041과 B053까지 94건. A024의 오류 기록도 포함한다. 25개 묶음의 SHA-256과 파일 수, 실행본 667개 파일, 두 부모의 물리 상태와 RGB-D를 확인한다.

| 구분 | A | B |
|---|---|---|
| 복원 지점 | A041 27틱 | B053 89틱 |
| 후속 백업 시작 번호 | A042 | B054 |

**복원 범위**　v31, 이전 실행본, 시연과 학습 기록, 제어 입력과 관측, 저장점, 다음 분기 계획. 인증 파일, Codex 개인 세션, 프로세스, 캐시, 진행 중 시연은 제외한다. 기존 서비스는 자동 시작하지 않는다.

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
```

공개 자료는 로그인 없이 읽는다. 복원 도구는 빈 위치에서만 실행한다. 로컬 사본을 사용할 때는 `manifest.json`과 `baseline/`의 상위 경로를 `--local`로 지정한다.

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
python -m rsi50.recovery_check
```

## 4. 재개 조건

- 위 단계는 복원과 검증만 수행한다. 기존 서버의 시연과 갤러리는 계속 실행된다.
- 사용자가 후속분 보존을 결정하면 A042, B054부터 새 기록을 별도 보존한다. 후속 기록을 적용할 때는 마지막 검증 지점과 다음 시연 번호를 다시 정한다.
- 동일 갤러리에 두 서버가 동시에 게시하지 않도록 전환 시 기존 게시기와 실행 상태를 확인한다. 게시 시 새 서버에서 `hf auth login`으로 해당 버킷 쓰기 권한을 설정한다.
- 아래 상태 조회는 서비스 시작 명령을 실행하지 않는다.

```bash
cd /data/phyrc-ultra-ab/code-v31
export PHYRC_ULTRA_AB=1 PHYRC_LANE=A PHYRC_WRIST_PLAN=08 PHYRC_STRATEGY=09
python -B -m rsi50.ab_launch status
```

실행을 재개하기로 결정한 뒤 1차 기준으로만 시작할 때는 같은 위치에서 `python -B -m rsi50.ab_launch start`를 사용한다. A042와 B054 번호가 기존 공개 갤러리에 남아 있으면 먼저 다음 번호와 업로드 경로를 분리한다.
