# L40S / L40 클린 서버 준비

이 절차는 RSI가 여러 쌍에 재사용할 **두 개의 독립 CP3 환경**을 준비한다. [야간 실행](README.ko.md#start)은 이 단계를 포함한다. 작업 끝에 `ready.json`이 생긴다. 준비 명령은 시연이나 제출을 시작하지 않는다.

## 필요한 자료

| 원본 | 사용할 구간 | 역할 |
| --- | --- | --- |
| [손목 재구성](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/latest.html#wrist-capture-79ec4d983d7b) | 2,895 동작 | 개발 배치 18207의 픽업부터 두 손목까지 |
| [소매 탐색](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/latest.html#wrist-advance-58a8e35f0fc6) | 첫 767 동작 | 손목 재시험과 팔꿈치 접근 |

두 원본 모두 V9.25의 `dev18207_c48139b8bb64`에서 이어진 기록이다. [당시 저장한 물리 상태](../docs/initial-experiment/score-first.ko.md#handoff)는 기존 장비에만 있었다. 기록된 동작 3,662개 사이에 옷이 안정되도록 30틱을 추가한다. 총 3,692틱은 시뮬레이션 기준 184.60초다. 옷과 손목 상태는 현장에서 다시 확인한다. 이전 시연의 지지 판정이나 점수는 이어받지 않는다.

## 설치와 준비

저장소 최상위에서 실행한다. [공식 CP3 환경](../docs/competition/SETUP.md)에 맞는 Linux, NVIDIA 드라이버, Docker와 NVIDIA Container Toolkit이 필요하다. `uv`, Git, Python 3, `flock`, `ffmpeg`의 libx264, `ffprobe`도 확인한다. `/data`에 쓰기 권한이 없으면 충분한 SSD 공간이 있는 다른 절대경로를 `BASE`로 지정한다. 이후 명령에서도 같은 위치를 쓴다.

```bash
set -euo pipefail
BASE=/data/phyrc-neckline
mkdir -p "$BASE"
nvidia-smi
docker ps
df -h "$BASE" /var/lib/docker 2>/dev/null || df -h "$BASE"
if [ ! -x "$BASE/.venv/bin/python" ]; then
    uv venv --python 3.12.16 "$BASE/.venv"
fi
PY="$BASE/.venv/bin/python"
uv pip install --python "$PY" -r neckline/requirements.txt
"$PY" -m pytest -q -p no:cacheprovider neckline
if [ ! -f "$BASE/recovery.json" ]; then
    "$BASE/.venv/bin/hf" auth whoami
fi
"$PY" -m neckline.prepare --base "$BASE"
```

- 비공개 [보관함](../README.md#새-서버에서-자료-확인) **읽기 권한**이 필요하다. 인증이 없다면 야간 실행 전에 서버 터미널에서 `hf auth login`으로 로그인한다. 이미 서버에 설정된 읽기용 HF_TOKEN도 사용할 수 있다. 토큰을 명령줄, 저장소, 갤러리에 넣지 않는다.
- 원본만 먼저 점검하려면 마지막 명령에 `--records-only`를 붙인다. 완료 후 같은 명령에서 이 옵션을 빼면 원본을 재사용한다.
- 최초 호출 시 HF revision을 고정하고 공개 갤러리에 기록된 두 `verified.json`의 SHA-256으로 원본을 찾는다. 전체 추적 파일 2개, 실행 정보와 필요한 동작 기록만 꺼낸다. 압축 객체 안의 다른 파일은 저장하지 않는다. V8 전체 백업, 모델, 영상 ZIP은 필요 없다.
- `A/`와 `B/`에 공식 CP3 `2d949c3`를 별도로 준비한다. 기본 이미지 `phyrc-2027:isaac-6.0.1`가 없으면 한 번 빌드한다. 공식 준비 스크립트가 내려받은 assets는 두 번째 환경에서 해시를 다시 확인한다.

## 다시 연결했을 때

| 파일 | 의미 |
| --- | --- |
| `recovery.json` | 원본 확인 완료. `replay.npz`와 `records/`를 함께 유지 |
| `ready.json` | 두 CP3 환경과 공통 명령 파일 준비 완료 |
| 둘 다 없음 | 기존 준비 프로세스가 끝났다면 같은 명령으로 재개 |

권한 오류는 HF 계정과 저장소 접근 권한부터 확인한다. 기존 파일의 해시가 다르면 덮어쓰지 않고 별도 `BASE`를 사용한다. 준비가 끝나면 [실험 안내](README.ko.md)에서 병렬 실행 단계로 이동한다. 로컬 원본, 영수증, 명령 파일은 Git에 추가하지 않는다.
