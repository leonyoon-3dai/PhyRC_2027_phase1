# PhyRC 착의 연구 기록과 운영 이력

[날짜별 기록](../ARCHIVE.md#chronology) · [Pilot 영상과 분석](../gallery/README.md) · [Atlas 그룹별 관제실](../active/atlas-mobile.ko.md#그룹별-시연-찾기) · [공식 변경과 비교 기준](../active/upstream.md)

## 실험 목표와 성과 기준

Isaac Sim에서 Stretch 4 두 대가 앉은 마네킹에게 티셔츠를 입힌다. 초기 배치에서 옷을 집어 양손을 서로 다른 소매로 통과시키고, 머리가 목둘레 밖으로 나온 뒤 옷의 앞면이 정면을 향하도록 한다. 당시 평가에서 픽업·두 소매·반대쪽 어깨·양쪽 위팔은 각 5점, 목 통과와 앞면 방향은 각 10점이다. 50점 원점수와 마지막에 양손·목·옷 방향 조건이 0.5초간 함께 유지되는 착의 성공을 별도로 집계한다. [평가표](../competition/EVALUATION.md)

시연 연구는 재파지, 지지 유지, 손목 접근, 정착 여부와 실패 복구를 해부학적 좌우별로 관측한다. Pilot 2는 픽업·첫 소매·반대쪽 어깨·왼쪽 위팔 항목에서 20/50점을 받았고 마지막에 왼쪽 위팔 덮임을 잃었다. Pilot 25는 팔꿈치 접근 비교의 기준 영상이며 로컬 평가에서 픽업 5점을 받았다. 확인한 회복 구간을 π0.5 행동 복제에 쓰고, 고정한 기준 정책에 잔차 RL을 붙여 별도의 초기 배치에서 비교하는 것은 후속 연구 계획이다. [Pilot 1–3 평가](../active/20261123-demonstrations.ko.md) · [Pilot 25–27 분석](../active/20261126-demo25-27-analysis.ko.md) · [학습 계획](../active/20261126-dressing-policy-research.ko.md)

## 시연 그룹과 출발 계보

| 계열 | 번호와 비교 단위 | 기록 |
| --- | --- | --- |
| E00–E36 | 11월 19일까지 정리한 별도 계열. 새 초기화, 행동 재생, 손·접근면·재파지 변경을 비교했다. | [원본 실행 ID·영상·직접 부모](../EPISODES.md) |
| G1 · Pilot | 1–45. 43개 번호와 40,191개의 카메라 관측 경계를 보존했다. 33·34는 계획, 39는 163전이 중단 기록이다. | [영상과 결과](../gallery/pilot45/README.ko.md) |
| G2 · 초기 Atlas | 12월 1일 좌우 비교 전 시연. 새 테이블과 기존 자세에서의 이어하기를 포함한다. | [11월 30일](../active/20261130-atlas-review.ko.md) · [12월 1일 그룹 기록](../active/20261201-atlas-review.ko.md#그룹과-비교-단위) |
| G3 · Atlas 33–70 | 좌우 레인과 라운드로 묶었다. 첫 비교에서 좌측은 Atlas 26의 239전이까지 행동을 재생하고 우측은 203전이의 물리 슬롯을 열었다. | [G3 비교와 승계](../active/20261201-atlas-review.ko.md) |
| G4 · Atlas 71–78 | 상체 작업에 맞춰 한 로봇씩 재파지하고 어깨를 볼 수 있도록 위치를 바꿨다. | [12월 2일 전략과 결과](../active/20261202-atlas-review.ko.md#오늘-바뀐-전략과-결과) |
| G5 · Atlas 79번 이후 | R0의 목둘레 유도와 R1의 시야 조정부터 시작했다. 이후 레인별 조작, 파지 유지·풀기, 정착 뒤 이어하기를 기록했다. | [12월 2일](../active/20261202-atlas-review.ko.md) · [12월 4일과 후속 이동](../active/20261204-atlas-review.ko.md) · [12월 7일 기록](#2026년-12월-7일-복원-후-시연) |

`atlas-demo0299-a01`처럼 시연 번호와 시도 번호를 함께 쓰고, 왼쪽·오른쪽 레인은 서로 다른 시뮬레이터를 뜻한다. 각 레인 안에는 R0와 R1이 모두 있다. 동일 부모에서 갈라진 경우 부모 실행 ID, 출발 전이, 출발 유형과 새 전이 범위를 함께 찾는다. 행동 재생과 근사 물리 슬롯 복원은 서로 다른 출발 방식이다. 한 부모의 재생 구간이 여러 자식에게 들어갈 수 있으므로 분석·학습 분할은 계보를 기준으로 묶는다. [출발점·방법 색인](../collection/catalog/README.ko.md) · [Atlas 복원 규격](../active/atlas-server.ko.md)

비교표는 당시 코드 리비전, 실제 셔츠–마네킹 마찰, 초기 테이블·시드와 출발 유형을 함께 읽는다. 예를 들어 11월 22–23일 Pilot 1–3은 마찰 0.35와 시드 43, 테이블 인덱스 2를 공유한다. 다른 물리 설정이나 초기 배치의 결과는 조건별로 집계한다. [Pilot 1–3 초기 조건](../active/20261123-demonstrations.ko.md) · [공식 변경과 적용값 확인](../active/upstream.md)

## 수집 시스템과 입출력

```mermaid
flowchart LR
    C["공개 RGB-D 5시야와 로봇 상태"] --> A["레인별 정책 또는 운영자 승인 동작"]
    A --> S["감독 · 행동 검증과 경계 기록"]
    S --> M["Isaac Sim의 Stretch 4 두 대"]
    M --> C
    C --> V["독립 영상 판독과 프레임에 연결한 피드백"]
    V --> S
    S --> H["HDF5 · 실행 원장 · 종료 슬롯"]
    H --> B["비공개 HF 백업과 복원 검증"]
    S --> O["소유자 관제실과 종료 영상 갤러리"]
```

| 계층 | 입력 → 출력 | 구현·읽을 자료 |
| --- | --- | --- |
| 공개 관측 | overview와 양 로봇 head·wrist 카메라의 RGB·depth·유효 마스크, 관절·베이스·그리퍼 상태, 공개 제어 목표, 직전 행동, 시뮬레이션 시간 | [공식 데이터 규격](../competition/DATA.md#public-observation-fields-and-frames) · [정책 인터페이스](../../config/policy_interface.json) |
| 정책·제어 | `float32 (2,9)`의 R0→R1 순서. 20 Hz에서 한 명령을 60 Hz 제어 3번, 240 Hz 물리 12번 동안 사용한다. 격리된 정책 결정과 운영자가 승인한 동작을 실행 원장에 남긴다. | [수집기](../../scripts/collect_operator.py) · [좌우 감독](../../participant/ops/dressing_atlas.py) · [체크포인트 실행기](../../participant/ops/atlas_continuation.py) |
| 독립 관측 | 동작 전·직후·정착 영상으로 파지·가림·진전을 검토하고 관측 ID를 실제 프레임 SHA에 연결한다. 레인별 원장에서 조작과 검토 모델·추론 강도를 각각 읽는다. | [영상과 개입 절차](../active/collection.md) · [프레임 피드백](../../participant/ops/atlas_visual_feedback.py) |
| 기록과 재현 | `policy.hdf5`의 `obs`·`actions`·`next_obs`는 허용 관측과 적용 행동이다. 검증·리플레이용 원본에는 `audit.hdf5`, `terminal-slot.json`과 NPZ·receipt, 실행 보고서, 적용 행동, 원장 및 영상이 있다. | [HDF5 구조](../competition/DATA.md#hdf5-layout) · [검증과 핀 복원](../active/atlas-server.ko.md) · [백업 구현](../../scripts/atlas_backup.py) |
| 결과 | 동작의 실측 효과, 영상 판독, 캡처 전수 QC, 공식 원점수와 `success`, 학습 선택을 따로 기록한다. 출발만 관측한 0전이 실행도 원장에 남기며 완성 캡처 집계에서 제외한다. | [평가 결과 필드](../competition/EVALUATION.md#result-json-fields) · [12월 7일 기록](#2026년-12월-7일-복원-후-시연) |

## 운영 이력과 열람 범위

| 시기·구성 | 확인할 수 있는 것 | 기록 |
| --- | --- | --- |
| 10월 초기 Brev 및 브라우저 | 사람 키보드 시연, 원격 뷰, 수집 터미널과 로컬 캡처. 11월에는 구간별 HOLD와 사용자의 재개 지시를 영상 경계에 연결했다. | [10월 26일 브라우저](../project/sessions/20261026-live.md) · [11월 16일 실제 움직임 장부](../collection/reviews/20261116-user-guided-movement-ledger.ko.md) |
| 11월 26–27일 Pilot 병행 실행 | 단독·동시 실행의 전이/분과 모델·시뮬레이터 시간을 비교했다. 시연 33·34에는 레인별 접속 주소와 동작 계획을 기록했다. | [27·28 성능 비교](../active/20261126-demo28-concurrency.ko.md) · [33·34 실행 계획](../active/20261127-demo33-34-plan.ko.md) |
| 11월 30일 이후 Atlas | 소유자 ChatGPT 로그인으로 5분할 좌우 영상, 전이 수, 상태, 피드백 화면을 연다. 종료 GIF와 포스터는 비공개 Site 저장소에 보존된다. 라이브 영상과 호스트 원본 MP4는 실행 서버 연결을 사용한다. | [휴대폰 관제 안내](../active/atlas-mobile.ko.md) · [관제실 운영](../active/atlas-observatory.ko.md) |
| 클린 서버로 이전 | 고정 HF 리비전의 데이터·증거를 복원하고 검증한다. 기존 비공개 Site에는 새 HTTPS 터널과 호스트 원본 키를 연결한다. 수집, 영상 원본, 터널, 백업, 갤러리는 독립 서비스로 운영된다. | [서버 복원](../active/atlas-server.ko.md) · [터널 재연결](../active/atlas-observatory.ko.md#클린-서버와-https-연결) |

공개 GitHub에서 연구 요약, 선별 영상, 수집·평가 코드와 데이터 규격을 볼 수 있다. [공개 저장소 첫 화면](../../README.md)

소유자 전용 Site에서 실시간 관측과 종료 GIF를 본다. 전체 HDF5, 물리 슬롯, 감독 증거와 복원 자료를 받으려면 비공개 Atlas 데이터셋의 접근 권한이 필요하다. 감독의 원시 물리·내부 파지·시드·평가 자료는 디버깅·재현·허용 평가용이며 정책 입력이나 행동 라벨에는 공개 규격을 적용한다. [자료 열람](../active/atlas-mobile.ko.md) · [비공개 Atlas 데이터셋](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas) · [허용 정보와 평가 규칙](../competition/RULES.md)

## 2026년 12월 7일 복원 후 시연

12월 5일에 보존한 좌측 `atlas-demo0295-a01@52`, 우측 `atlas-demo0304-a01@102`를 새 호스트에서 복원했다. 다음 표는 12월 7일 09:47 KST까지의 로컬 종료 원장과 실행 보고서다. 모든 시도는 체크포인트에서 출발했다. 새 행동 300전이의 5개 캡처가 전수 QC를 통과했고, 301·312번은 복원 화면과 종료 슬롯을 남긴 0전이 관측이다. 아래 회차의 공식 평가값은 `null`이다. [12월 5일 복원 인계](../active/atlas-recovery-20261205.md)

원장의 조작·검토 설정은 모두 GPT‑6.2 Sol Ultra다. 실제 동작과 모델 호출은 실행별 `output/atlas-continuations/<run_id>/report.json`과 `actions.json`에서 확인한다. [레인별 모델과 복원 상태 확인](../active/atlas-server.ko.md#사용자가-재개를-요청했을-때)

| 레인 · 실행 | 출발 | 종료 KST · 신규 전이 | 확인한 결과 |
| --- | --- | --- | --- |
| 우측 · `atlas-demo0306-a01` | `atlas-demo0304-a01@102` | 09:18:00 · 256 · QC 통과 | R0 팔 31.542 mm 하강, R1 팔 25.343 mm 상승. 다음 동작 지시를 받고 정착 경계에서 종료했다. |
| 좌측 · `atlas-demo0297-a01` | `atlas-demo0295-a01@52` | 09:22:47 · 4 · QC 통과 | R0 반시계 원호는 약 0.392° 진행했다. 동작 중 간격 하한 확인을 통과하지 못해 정착 자세를 저장했다. |
| 우측 · `atlas-demo0308-a01` | `atlas-demo0306-a01@256` | 09:24:00 · 4 · QC 통과 | R0 차체 1.299 mm 후진, R1 팔 0.268 mm 상승. 고정하기로 한 팔 또는 집게 목표가 변해 중단했다. |
| 우측 · `atlas-demo0310-a01` | `atlas-demo0308-a01@4` | 09:36:20 · 12 · QC 통과 | 종료 슬롯의 두 집게가 열렸고 옷감 부착이 없었다. 천과 카메라 가림으로 시야 정렬 및 이동 통로를 확정하지 못해 차체 이동을 보류했다. |
| 좌측 · `atlas-demo0299-a01` | `atlas-demo0297-a01@4` | 09:36:35 · 12 · QC 통과 | 두 집게의 열림 명령과 종료 슬롯의 부착 해제를 확인했다. 물리적 손가락 각도 기준에서 열림 전체 확인이 보류돼 차체 이동을 시작하지 않았다. |
| 우측 · `atlas-demo0312-a01` | `atlas-demo0310-a01@12` | 09:46:09 · 0 · 출발 관측 | 두 차체의 후진 방향은 보였으나 R1 집게 오른쪽의 접힌 천이 이동 간격을 가렸다. 새 후진 명령을 보류했다. |
| 좌측 · `atlas-demo0301-a01` | `atlas-demo0299-a01@12` | 09:46:39 · 0 · 출발 관측 | R1 집게 근처의 천 걸림 가능성을 해소하지 못해 새 후진 명령을 보류했다. |

이 시점의 로컬 Atlas 원장은 종료 실행 350건과 캡처 QC 통과 292건이다. 당시 읽어 검증한 비공개 백업 `6d9e705659bae88b38a05432c6fe3078d9256d02`의 원장은 종료 346건과 QC 통과 290건이며 새 회차 중 306·297·308번까지 포함한다. 백업 수를 로컬 결과와 따로 기록한다. [고정 백업과 매니페스트](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/tree/6d9e705659bae88b38a05432c6fe3078d9256d02) · [소유자 종료 갤러리](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/)

12월 7일 10시 43분 KST에 완료한 최종 백업에서는 로컬과 원격 종료 원장 350건이 일치했다. 캡처 QC 통과는 292건이며, 전체 매니페스트에는 41,891개 항목이 있다. 이전 리비전 대비 새로 반영하거나 변경한 파일 80개는 약 49.5MB다. 301·312번의 전이 0 종료 슬롯, 보고서와 두 종류 HDF5는 당시 QC 판정과 함께 보존했다. [Atlas 최종 비공개 고정 리비전](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/tree/d9264e8cc2f5890b8a9cd196eca303a4535a0b3d)
