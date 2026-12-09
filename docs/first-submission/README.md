# 첫 제출 · 6개 시연에서 검증한 ZIP까지

[수집 방식별 데이터 지도](data.ko.md) · [실험·백업 색인](history.json) · [고정 분할](studio.json) · [결과 검토표](results.ko.md) · [양팔 정책 연구계획서 (PDF)](dressing-policy-research.ko.pdf) · [첫 점수 이후 연구](research.ko.md) · [구현](../../participant/first_submission/)

**지금 검토할 결정은 마찰 0.5의 독립 시연만으로 작은 정책을 먼저 제출하는 것이다.** 목표는 이 정책이 무작위 시작에서 어디까지 가는지 측정하는 것이다. 사용자가 확인한 양쪽 어깨 부근의 옷 위치는 중요한 단서다. 목 뒤로 넘긴 50점 시연은 없다. 이전 마찰 조건, 행동 재생, 중간 상태 복원, 불완전 원본은 [별도 색인](data.ko.md)에 남긴다.

| 단계 | 2026년 12월 9일 실행 결과 | 확인할 자료 |
|---|---|---|
| 원본 | 마찰 0.5 독립 시연 6건, 80,472,074,240바이트. 아카이브 해시와 전체 27,633전이 검사 통과 | `output/bc-review/profile.md` |
| 행동 복제(BC) | L40S에서 5개 시연으로 40 epoch 학습. 독립 검증 시연에서 epoch 3 선택. 가중 MSE 0.10094, 중립 0.14533 | `output/bc-001/metrics.json` |
| ZIP | 정책과 가중치 2개 파일, 802,258바이트. 격리된 프로세스에서 로드·reset·호출 검사 통과 | `output/bc-001/candidate/receipt.json` |
| 로컬 평가 | 공식 환경 900초·시드 42에서 0/50, 미성공. 동일 ZIP 해시 확인 | [실제 결과와 접수 상태](results.ko.md#seed-42) |
| Codabench | 2026년 12월 9일 22:45 KST 접수 · ID `1095281`. 형식 검사 통과, `Scoring` | [접수 기록](results.ko.md#codabench-1095281) |

[주최 측 일정](https://emprise.cs.cornell.edu/phyrc/challenge-2027/#schedule)상 마지막 중간 마감은 **12월 13일 20:59 KST**, 최종 마감은 **12월 16일 20:59 KST**다. 각각 12월 12일·15일 23:59 AoE에 해당한다. 중간 평가는 숨은 배치 1개, 최종 평가는 3개다. 일정이 바뀔 수 있으므로 제출 전 공지를 확인한다. 각 마감에서 마지막으로 승인된 파일이 대상이다.

## 클린 서버의 Codex에 전달할 문장

> 저장소 루트에서 이 문서와 결과 검토표를 읽고 첫 BC 제출 준비를 재개해 주세요. 아래 순서로 완료된 단계의 해시를 확인해 재사용하고 새 결과는 별도 폴더에 남기세요. 비공개 원본을 검증한 뒤 분포와 제외 사유를 보여 주세요. 실제 학습, ZIP 독립 검사, 공식 저장소에서 짧은 평가와 900초 로컬 평가까지 진행해 주세요. 시드별 원점수·성공·지연·ZIP 해시와 경로를 보고하고 멈추세요. 업로드와 후속 학습은 별도 요청 후에 진행합니다.

## 1. 학습 호스트 준비

Linux x86-64, Python 3.12, NVIDIA GPU 한 장, Docker와 NVIDIA Container Toolkit을 기준으로 한다. 예시는 L40S와 CUDA 12.8 호환 드라이버다. 가상환경에 설치하는 훈련용 Torch와 공식 이미지에 포함된 평가용 Torch는 서로 독립적이다. [공식 설치 안내](../competition/SETUP.md)에서 시스템 요구 사항과 라이선스를 확인한다. 디스크는 원본·임시 압축 해제에 약 100 GB, 시뮬레이터·캐시·로그를 합쳐 총 250 GB 이상 여유를 권장한다. 저장 위치가 나뉘면 각각 확인한다.

아래 블록은 같은 셸에서 차례로 실행한다. 이미 복제한 경우 해당 디렉터리에서 시작한다. 기존 서버의 수집 환경을 바꿀 필요가 없다.

```bash
git clone https://github.com/leonyoon-3dai/PhyRC_2027_phase1.git
cd PhyRC_2027_phase1
set -euo pipefail
nvidia-smi
df -h .
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r participant/first_submission/requirements.txt
python -m pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cu128
python -c 'import torch; assert torch.cuda.is_available(); print(torch.__version__, torch.cuda.get_device_name())'
python -m participant.first_submission.history --check
OMP_NUM_THREADS=1 PYTHONPATH=src/PhyRC_Sim python -m pytest -q tests/test_first_*.py tests/test_capture_validation.py tests/test_physics_profile.py tests/test_episode_studio_upload.py
```

다시 접속하면 저장소 루트에서 `source .venv/bin/activate` 후 아래 변수를 복원한다. 같은 학습을 다시 시도할 때는 `RUN`만 새 이름으로 바꾼다. 셸 기록과 Git에 토큰을 넣지 않는다.

```bash
export DATA="$PWD/output/bc-data"
export RUN="$PWD/output/bc-001"
export OFFICIAL="$(dirname "$PWD")/PhyRC_official_cp3"
hf auth login
hf auth whoami
```

## 2. 고정 원본을 복원하고 검토

[Studio 비공개 데이터셋](https://huggingface.co/datasets/leonayoon/phyrc-interactive-episodes-v1)에 대한 읽기 권한이 필요하다. [복원 코드](../../participant/first_submission/stage.py)는 각 리비전의 파일 크기와 SHA-256, 묶음 안팎의 매니페스트, 마찰 0.5 적용 기록, 사람 조작과 명시적 종료를 확인한다. [전이 검사](../../participant/collection/validate_capture.py)는 두 HDF5 무결성, 행동과 관측의 대응, 0.05초 간격, 물리 틱, 경계와 종료 표지를 검사한다. QC에서만 audit을 대조한다.

```bash
python -m participant.first_submission.stage --root "$DATA"
python -m participant.first_submission.profile --root "$DATA" --out output/bc-review
cat output/bc-review/profile.md
```

- 하나라도 다르면 완성된 `index.json`이 발급되지 않는다. 권한·디스크·문제 에피소드의 영수증을 확인한 후 같은 경로로 재시도한다. 이미 완료된 원본은 다시 검사하며 정상인 tar는 다시 받지 않는다. 충돌하는 원본은 보존하고 별도 위치에서 비교한다.
- [분포 보고서](../../participant/first_submission/profile.py)는 각 회차의 R0·R1 활성, 동시 명령, 연속 중립 구간과 그때의 실제 로봇 속도, 그리퍼 열기·닫기, 검증된 평가 유무를 구분한다. 보고서가 존재하면 먼저 읽고 새로 계산할 때만 다른 `--out`을 쓴다.
- 14,454전이 한 건이 학습 전이의 59.9%다. 처음에는 정착·재파지·실수를 모두 포함한 완결 시연을 기준으로 삼는다. 첫 결과를 본 뒤 긴 회차의 가중치, 명백한 대기와 잘못된 행동의 영향을 하나씩 비교한다. 3,494전이 검증 회차를 선택한 이유는 최근 버튼 조작의 긴 연속 구간을 통째로 남기면서 최장 회차와 최근 4,992전이를 학습에 유지하기 위해서다. 별도 시험 세트는 아직 없다.

## 3. BC 학습과 제출 후보 생성

```bash
mkdir -p "$RUN"
git rev-parse HEAD > "$RUN/source.txt"
python -m pip freeze > "$RUN/packages.txt"
nvidia-smi > "$RUN/host.txt"
python -m participant.first_submission.train --root "$DATA" --out "$RUN" \
  --device cuda --epochs 40 --batch-size 128 --lr 0.001 --seed 42 | tee "$RUN/train.log"
python -m participant.first_submission.release pack --root "$DATA" --out "$RUN"
cat "$RUN/candidate/receipt.json"
```

| 구성 | 학습과 실행에서 맞춘 조건 |
|---|---|
| [입력 및 모델](../../participant/first_submission/policy.py) | 공개 RGB 5장 각각 32×32, 관절·베이스·파지점·손가락 간격·제어 목표·집게 의도 76차원. 공통 CNN과 로봇 상태 인코더를 합친 196,588개 학습 파라미터. 깊이·점수·시드·내부 천 상태·평가 JSON은 모델 입력에서 제외한다. |
| [표본과 캐시](../../participant/first_submission/cache.py) | `policy.hdf5`의 현재 관측을 같은 행의 실제 행동과 짝짓는다. HDF5의 분리된 카메라와 실행 시 배열 순서를 일치시킨다. 학습 분할로만 정규화한다. 원본 해시와 전처리 코드에 따라 축소한 배열을 캐시한다. |
| [학습](../../participant/first_submission/train.py) | AdamW와 코사인 학습률을 사용한다. 활성 축과 희귀한 집게 명령에 별도 가중치를 준다. 미래 8전이에 0.85의 거듭제곱 가중치를 주며 에피소드 끝 이후는 손실에서 제외한다. 검증 시 실제 실행할 2전이 단위의 가중 MSE가 가장 낮은 epoch를 저장한다. |
| 추론 | 8전이 중 2전이만 실행하고 0.1초마다 새로 예측한다. 매 정책 호출에 R0, R1 순서로 유한한 `float32 (2,9)`를 보낸다. 속도 크기 0.02 미만은 0, 집게는 ±0.5를 넘을 때만 열거나 닫는다. reset 때 남은 명령을 비운다. |
| [패키징](../../participant/first_submission/release.py) | 고정 분할, 학습 완료, 소스·지표·가중치 해시를 대조한다. ZIP 루트는 `policy.py`, `checkpoint.pt` 두 파일뿐이다. 원본·토큰·로그·추가 Dockerfile은 제외한다. 격리한 임시 디렉터리에서 ZIP을 열고 공식 호출 방식으로 reset과 합성 입력 100회 지연을 검사한다. |

`metrics.json`은 검증 시연의 기록된 관측에서 계산한 오차다. `candidate/receipt.json`의 `beats_hold_on_validation`이 거짓이거나 집게 재현율이 0이면 원인을 우선 점검한다. 낮은 회귀 오차만으로 실제 착의 성공을 판단할 수 없다. [결과를 읽는 순서](results.ko.md)

## 4. 공식 환경에서 같은 ZIP 평가

[공식 체크포인트 3](https://github.com/rirolab/PhyRC_2027_Challenge/commit/2d949c3addc9c224342bf4b9cafbf164d4dcc4cb)을 별도 경로에 받는다. 포크의 수집용 코드·기존 어댑터와 혼합하지 않는다. 이미 준비된 동일 복제본이면 새로 복제할 필요가 없다. 공식 최신 커밋이 이 버전에서 바뀌었으면 규격과 물리 차이를 확인한다.

```bash
git clone https://github.com/rirolab/PhyRC_2027_Challenge.git "$OFFICIAL"
git -C "$OFFICIAL" checkout --detach 2d949c3addc9c224342bf4b9cafbf164d4dcc4cb
(
  cd "$OFFICIAL"
  unset PHYRC_IMAGE
  ./run.sh doctor
  ./run.sh build
  ./run.sh prepare
  ./run.sh smoke
)
```

`PHYRC-SMOKE-PASS`를 확인한다. 공식 이미지의 Torch와 torchvision을 바꾸지 않는다. 아래 명령은 매번 ZIP을 새 경로에 풀고 공식 `evaluate_policy.py`를 호출한다. 연습용 물리·고정 배치 환경변수는 전달하지 않는다. GUI나 다른 평가와 동시에 돌리지 않는다.

```bash
python -m participant.first_submission.release evaluate --official "$OFFICIAL" --out "$RUN" --seconds 1 --seeds 42
python -m participant.first_submission.release evaluate --official "$OFFICIAL" --out "$RUN" --seconds 900 --seeds 42
```

1초 실행은 인터페이스 검사다. 900초는 시뮬레이션과 추론을 합친 예산이며 실제 서버 경과 시간은 다르다. 여유가 있으면 같은 ZIP으로 `--seconds 900 --seeds 42 43 44`를 실행해 공통 배치 세 개를 비교한다. 평가가 끝나면 [결과 검토표](results.ko.md)에서 지정한 파일을 읽는다. **제출용 파일은 900초 예산의 유효한 평가 폴더 안에 생기는 `submission.zip`이다.** 짧은 실행이나 임의로 선택한 체크포인트를 제출하지 않는다.

## 5. Codabench 접수와 다음 결정

1. [공식 참가 안내](https://emprise.cs.cornell.edu/phyrc/challenge-2027/)와 [제출 규격](../competition/POLICY.md#preparing-a-submission)을 확인한다. RTX 3090에서 정책 예산은 12 GB다. 학습 호스트의 단독 추론 측정과 Isaac 동시 실행 결과를 구분한다.
2. 사용자가 결과를 검토한 뒤 [Codabench 대회 18366](https://www.codabench.org/competitions/18366/)의 승인된 팀 계정에서 해당 ZIP 하나만 제출한다. 이 저장소는 자동 업로드하지 않는다. [검토표](results.ko.md)에 승인 ID와 ZIP 해시, 제출 시각, 채점 상태를 기록한다.
3. 유효한 0점도 남긴다. 형식 승인·중간 공개 점수·최종 순위는 구분한다. 제출 후 결과가 나오면 [후속 연구 계획](research.ko.md)의 첫 실패 단계부터 다시 검토한다.
