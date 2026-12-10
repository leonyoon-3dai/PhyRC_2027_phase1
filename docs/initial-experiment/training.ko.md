# 두 VLA의 학습과 복원

실험 A는 고정 목록의 기존 시연 10개에서 뽑은 6,658전이를 학습하고, 별도 Studio 시연의 2,000전이를 검증에 쓴다. 실험 B는 A의 실패 분석에서 필요한 장면을 고르고, Astra가 시뮬레이터에서 실제로 실행한 교정 구간을 A의 학습 자료에 더한다. 두 정책은 매번 같은 공개 사전학습 가중치에서 시작한다. 참조 시작 자세와 그 자손은 같은 데이터 계보에 둔다. [원본 목록](selection.json)

| 조건 | π0.5 | SmolVLA |
|---|---|---|
| 관측·행동 | 오버뷰, 양쪽 손목 RGB, 공개 상태 32차원 → 두 로봇의 정규화 명령 18개 | 동일 |
| 학습 대상 | Gemma·행동 모듈 LoRA와 행동 입출력 투영 | 공개 행동 모듈과 상태·행동 투영, 시각·언어 인코더 고정 |
| 배치·업데이트 | 2 × 12,800회 | 8 × 3,200회 |
| 옵티마이저 설정 | 학습률 0.0002 → 0.00002, 준비 64회 후 코사인 감쇠 | AdamW, 학습률 0.0001 → 0.00001, 준비 32회 후 코사인 감쇠 |
| 예측·실행 | 10행동 예측 후 2개 실행 | 동일 |
| 예상 시간 | L40S 파일럿 3,001회 20분 59초 기준 약 90분 | L40S 파일럿 751회 2분 38초 기준 약 12분 |

A와 B에 각각 **25,600개 학습 시작점**을 배정한다. 시드 42로 블록마다 전체 학습 행을 섞고 중복 없는 6,400행을 고른다. 이를 네 번 반복한다. 모델 간에는 같은 블록의 같은 행 순서를 사용한다. A의 네 블록을 합치면 6,658행 모두 적어도 한 번 등장한다. B의 실제 원본·교정 노출 수는 확정된 B 목록과 샘플 순서로 계산한다. B의 총 행 수가 늘어도 업데이트 횟수는 같다. 시간 추정에는 시뮬레이션 평가와 환경 설치가 별도로 필요하다. [파일럿의 L40S 측정](../table-pickup-pilot/README.md)

가중치 업데이트 전과 블록 1–4 종료 때 같은 검증 2,000행의 디코딩 행동을 평가한다. 업데이트한 체크포인트 중 가중 MSE가 가장 낮은 것을 고른다. 동률이면 먼저 나온 것을 고른다. 채점용 행동 빈도 가중치는 A의 기존 학습 행으로 고정한다. 상태와 행동 정규화 통계는 각 실험 학습 자료에서만 구한다. 구간 경계에서 다음 동작 목표가 다른 시연으로 넘어가지 않는다. 60초 과제의 영상·점수는 체크포인트 선택 후 별도 측정한다. [평가 절차](evaluation.ko.md)

두 라운드의 학습에는 같은 전체 착의 지시문을 쓴다. 미확인 영상에 프레임 단위의 성공 라벨을 붙이지 않는다. 단계별 평가에서는 같은 전체 지시문 뒤에 해당 단계의 영어 지침을 붙인다. `PHYRC_STAGE_INSTRUCTION`을 각 정책을 불러오기 전에 설정하며, Smol 작업 프로세스에도 전달한다. 모델은 학습 중 해당 단계별 추가 문구를 보지 않는다. [고정 지시문과 샘플링 코드](../../participant/initial_experiment/training_plan.py)

## 기존 자료에서 A 만들기

저장소 루트에서 실행한다. 아래 경로는 현재 학습 서버의 비공개 작업 디렉터리다. `--pilot-cache`는 기존 7개 클립을 다시 변환하는 시간을 줄인다. 해당 인수를 생략하면 복원한 원본 HDF5에서 전부 다시 만든다. 고정 목록과 원본 QC, SHA-256, 계보, 분할과 원본 전이 번호를 검사한다. 출력은 새 디렉터리에 기록한다.

```bash
R=/data/phyrc-initial
python -m participant.initial_experiment.select_existing --restore \
  --studio "$R/studio" --historic "$R/sources"
python -m participant.initial_experiment.prepare_data --out "$R/cache-A" existing \
  --studio "$R/studio" --historic "$R/sources" --pilot-cache "$R/pilot-compact/data"
```

준비에는 NumPy, Pillow, h5py와 PyTorch가 필요하다. 비공개 원본 복원에는 권한이 있는 Hugging Face 계정이 필요하다. 정책 입력에는 공개 카메라와 상태만 사용한다.

## 증강 B 만들기

A의 개발용 실패 진단을 파일로 보존한 뒤 교정 시연을 녹화하고 영상을 검토한다. 비공개 `augment.json`의 최상위 키는 `base_manifest_sha256`, `diagnosis_sha256`, `windows`다. 각 구간에는 다음 필드를 기록한다.

| 필드 | 기록할 값 |
|---|---|
| `source`, `family`, `split` | 실행 ID, 초기화·재생 부모의 학습 계보, `train` |
| `capture_dir`, `policy_sha256`, `audit_sha256` | 선택 파일 기준 실제 DatasetWriter 캡처 경로와 두 HDF5의 해시 |
| `model`, `effort`, `review` | `gpt-6.2-astra`, `ultra`, 재검토해 채택한 구간은 `accepted` |
| `tasks`, `friction` | 관련 과제 번호 목록과 시뮬레이터 마찰값 |
| `interval`, `first_new_action` | 캡처 행 번호 기준 반열림 구간 `[start, stop)`과 재생 접두부 다음의 첫 신규 행동 번호 |

B 생성기는 같은 A 캐시를 읽고, 검증용 계보·중복·겹치는 행동·재생 접두부를 검사한다. 새 캡처의 전체 QC와 원본 해시가 맞아야 교정 행동을 추가한다. 평가용 시작점·영상은 생성 프롬프트에서 제외한다.

```bash
python -m participant.initial_experiment.prepare_data --out "$R/cache-B" augmented \
  --base-cache "$R/cache-A" --augmentation "$R/augment.json" --diagnosis "$R/dev-diagnosis.json"
```

## 학습과 오프라인 번들

π0.5는 OpenPI `215abfb217dbac7d5f1273282331b9b1866c0479`의 Python 3.11 환경에서 `GIT_LFS_SKIP_SMUDGE=1 uv sync --frozen --no-dev`를 실행하고 h5py 3.12.1을 사용한다. SmolVLA는 Python 3.12.16의 독립 환경에서 아래 고정 패키지 목록을 설치한다. 공개 원본 가중치 다운로드 후에는 두 학습 모두 로컬 파일을 사용한다. [SmolVLA 패키지 버전](../../participant/table_pickup_pilot/smol-requirements.txt) · [OpenPI 리비전](https://github.com/Physical-Intelligence/openpi/tree/215abfb217dbac7d5f1273282331b9b1866c0479)

```bash
uv venv --python 3.12.16 "$R/env-smol"
uv pip install --python "$R/env-smol/bin/python" --no-deps \
  -r participant/table_pickup_pilot/smol-requirements.txt
"$R/env-smol/bin/python" -m participant.table_pickup_pilot.smol_assets --out "$R/smol-assets"
# google-crc32c가 설치된 Python에서 실행
python -m participant.table_pickup_pilot.vla_assets "$R/pi-assets"
```

아래 명령에서 `ROUND=A`를 `ROUND=B`로 바꾸면 증강 라운드를 실행한다. GPU 한 장에서 한 모델씩 실행한다.

```bash
ROUND=A
"$R/env-smol/bin/python" -m participant.table_pickup_pilot.smol_train \
  --manifest "$R/cache-$ROUND/manifest.json" --base "$R/smol-assets/base" \
  --processor "$R/smol-assets/vlm" --batch 8 --val-batch 16 --out "$R/$ROUND-smol"
python -m participant.table_pickup_pilot.smol_bundle --run "$R/$ROUND-smol" \
  --base "$R/smol-assets/base" --processor "$R/smol-assets/vlm" \
  --out "$R/bundle-$ROUND-smol" --image phyrc-initial-smol:cp3

XLA_PYTHON_CLIENT_PREALLOCATE=false "$R/openpi/.venv/bin/python" \
  -m participant.table_pickup_pilot.vla_train --manifest "$R/cache-$ROUND/manifest.json" \
  --openpi "$R/openpi" --base "$R/pi-assets" --batch 2 --out "$R/$ROUND-pi05"
python -m participant.table_pickup_pilot.vla_bundle --run "$R/$ROUND-pi05" \
  --base "$R/pi-assets" --openpi "$R/openpi" --dest "$R/bundle-$ROUND-pi05"
```

각 라운드의 `metrics.json`은 수행한 업데이트, 데이터 해시, 검증 이력, 실제 경과 시간과 채택한 체크포인트를 기록한다. `best-heldout.npz`로 같은 검증 행에서 예측 행동과 목표를 짝지어 비교할 수 있다. 생성한 번들은 ZIP과 SHA-256으로 식별한다.
