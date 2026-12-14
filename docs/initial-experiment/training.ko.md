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

**클린 서버 실측 · 12월 10일 12:45 KST.** 시작 자세 재생을 마친 뒤, L40 한 장에서 π0.5 학습과 Isaac Sim 개발 실행 두 건(Astra·SmolVLA)을 동시에 돌렸다. 12초 동안 GPU 연산 사용률은 평균 95.3%, 온도는 48–51°C였다. VRAM 28.3GiB를 사용했고 16.1GiB가 남았다. CPU는 14 vCPU 중 평균 26.6%를 사용했고, 시스템 RAM 70.7GiB 중 46.1GiB를 쓸 수 있었다.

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
| `model`, `effort`, `review` | `gpt-6.3-astra`, `ultra`, 재검토해 채택한 구간은 `accepted` |
| `seed`, `stage`, `tasks`, `friction` | 훈련 리셋 시드, 실제 지시한 과제, 관련 과제 번호 목록과 마찰값 |
| `capture_manifest_sha256` | 영상 검토 시점의 `capture.json` 해시 |
| `interval`, `first_new_action` | 캡처 행 번호 기준 반열림 구간 `[start, stop)`과 재생 접두부 다음의 첫 신규 행동 번호 |

B 생성기는 같은 A 캐시를 읽고, 검증용 계보·중복·겹치는 행동·재생 접두부를 검사한다. 새 캡처의 전체 QC와 원본 해시를 확인한다. 선택표에 적은 모델, 추론 강도, 시드, 과제, 계보, 신규 행동 시작점과 진단 문서 해시를 캡처 원장 및 원본 HDF5 메타데이터와 대조한다. B 캐시의 각 교정 구간에는 `model_id`, `effort`, `cli_version`, `cli_usage_model`을 보존한다. 평가용 시작점·영상은 생성 프롬프트에서 제외한다.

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

### 실패 분석 후 실제 증강용 시연 녹화

새 Astra 실행은 `gpt-6.3-astra`와 `ultra`로 고정한다. `launch.json`에 요청 모델과 추론 강도, CLI 버전을 기록한다. `codex-cli 0.177.4`의 각 턴에서 사용량 기록의 모델과 요청 설정을 확인한 뒤 행동을 전송한다. 사용량 근거가 없거나 응답에 다른 모델이 표시되면 중단한다. 다른 모델로 재시도하지 않는다. 종료 시 모든 결정을 다시 검사해 `capture.json`과 `qc.json`에 결과를 남긴다.

A 개발 실행의 실패 장면과 필요한 교정 동작을 진단 파일에 먼저 기록한다. 아래는 수집 시 사용하는 형식 예시다. 이 명령의 61001은 신규 학습용 배치이며, 평가에 예약한 80131·92821 및 과거 시연·개발 배치는 수집기가 제외한다. `--condition B`는 이 시연의 사용 목적을 지정한다. 시연을 모델 학습에 실제로 넣으려면 구간 검수와 B 캐시 생성까지 완료해야 한다.

```bash
python -m participant.initial_experiment.trial \
  --official "$CP3" --stage 1 --seed 61001 --condition B --model astra \
  --examples "$R/reviewed-training-examples.json" --collect-family astra-training-seed-61001 \
  --diagnosis "$R/dev-diagnosis.json"
```

경로는 공식 체크아웃 안의 `output/initial-collection/<run>/capture/`다. 실제 20 Hz 행동마다 공개 관측·적용 행동·다음 관측을 공식 `DatasetWriter`로 기록한다. 평가기 근거와 계보는 `audit.hdf5`에, 학습 가능한 관측과 행동은 `policy.hdf5`에 남는다. 정상 종료 후 모든 행동이 실제 Astra 응답과 일치하는지 확인하고 `capture.json`에 원본 해시를, `qc.json`에 전수 검사 결과를 쓴다. 성공·실패 판정은 후속 구간 검토에서 기록한다. 중단되거나 QC에 실패한 실행은 학습 구간으로 사용할 수 없다. [수집 및 계보 검사 코드](../../participant/initial_experiment/training_capture.py)

T2·T3·T5·T6에서 같은 학습 배치의 확인된 자세로 시작할 때는 `--prefix prefix.npy --training-prefix-review review.json`을 추가한다. 시연의 재생분은 저장 HDF5에서 제외하므로 `first_new_action`은 0이고 실제 재생 길이는 `replayed_before_capture`다. `review.json`에는 `review`(`accepted`), `stage`, 시작 자세를 확인한 `visual_evidence`, `prefix_sha256`, `capture_dir`, `capture_manifest_sha256`, `parent_action_stop`(부모의 신규 행동 중 재생할 행 수)을 넣는다. 경로는 검토 파일 기준이다. 수집기가 부모의 전수 QC, 배치·계보, 조상 재생분과 실제 행동 배열을 대조한다. 같은 시작 배치에서의 모든 분기에 같은 학습 계보를 적용한다.

과거 `gpt-6.2-astra` 시연은 원래 표시를 유지한다. 검토를 마친 학습용 부모의 행동은 캡처 전 자세 재생에만 쓸 수 있다. 이 경우 부모 원장과 감사 자료에서 모델과 추론 강도를 대조하고 자식 원장의 `parent`에도 부모 모델과 추론 강도를 기록한다. 재생한 행동은 새 교정 구간에서 제외한다.
