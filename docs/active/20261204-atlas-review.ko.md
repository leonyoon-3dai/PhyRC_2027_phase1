# 12월 4일 Atlas 마감과 복구

12월 4일 16:04 KST에 수집 창을 `drained`로 마감했습니다. 16:30:07 KST에 데이터와 복구용 소스를 담은 최종 리비전이 확정됐습니다. 캠페인 원장의 종료 기록 302건은 고유 실행 ID 302개와 시연 번호 262개에 해당합니다. 같은 시연 번호의 재시도는 원래 번호 아래에 모읍니다. 12월 3일 마감의 종료 기록 214건에 88건이 추가됐습니다.

| 레인 | 종료 시연 | 보존한 재개 자세 | 재현 계획 |
|---|---|---|---|
| 좌측 | 263번 · 48전이 · 캡처 QC 통과 | 261번 종료 · 392전이 | 265번에서 R0 파지를 유지하고 시계 방향 원호와 팔 하강을 순서대로 재현. R1은 열린 상태로 정지 |
| 우측 | 266번 · 256전이 · 캡처 QC 통과 | 264번 검토 슬롯 · 160전이 | 268번에서 두 베이스와 R1을 중립으로 두고 R0 팔 하강을 재현 |

두 종료 보고서의 활성 단계는 `carried_to_hands`입니다. 이 기록의 QC는 캡처 전수 검증 결과입니다. 공식 득점은 유효한 종료 평가가 있는 회차에서 별도로 읽습니다.

## 원본과 복원

- [12월 4일 최종 리비전](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/tree/0bd22b99f5d2b5543ece5a0e036dcaf753a8eeaf)에는 매니페스트 항목 35,826개와 약 100 GB의 자료가 있습니다. `main`의 10:59 KST 기록과 우선 백업 브랜치는 이전 단계의 증거입니다.
- [수집 원장](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/0bd22b99f5d2b5543ece5a0e036dcaf753a8eeaf/output/atlas/campaign.json)은 종료·재시도 상태의 기준입니다. [다음 세션 인계](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/0bd22b99f5d2b5543ece5a0e036dcaf753a8eeaf/output/atlas/next-session.json)는 위 두 재현의 시작 자세와 승인된 동작을 기록합니다.
- [클린 서버 복원](atlas-recovery-20261204.md)에서 고정 SHA를 사용합니다. [비공개 관제실](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/)에서 라이브 상태를, [종료 갤러리](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/)에서 검증 영상과 시도별 종료 기록을 확인합니다.

## 원장 집계와 중복 처리

| 기준 | 12월 3일 누적 | 12월 4일 추가 | 12월 4일 누적 |
|---|---:|---:|---:|
| 종료 실행 ID | 214 | 88 | 302 |
| 캡처 QC 통과 | 176 | 76 | 252 |
| 원장 기록 전이 합계 | 19,344 | 13,966 | 33,310 |

12월 4일에 추가된 88건은 모두 기존 체크포인트에서 시작했습니다. 종료 이유는 운영자 피드백 59건, 판정 보류 15건, 기술 중단 5건, 검증 실패 4건, 완료 3건, 계획 종료 2건입니다. GIF와 정지 화면은 실행 ID와 콘텐츠 해시로 묶고, 같은 시연 번호의 여러 시도는 한 카드에 표시합니다. 원장의 여러 리비전에 포함된 동일 실행은 한 번 집계합니다.

## 복구 서버 점검

NVIDIA L40에서 Isaac Sim 6.0.1 공식 스모크 테스트를 통과했습니다. 37개 제어 프레임에서 두 로봇의 관절 이동과 집게 열기·닫기를 확인했습니다. 체크포인트 저장 후 다시 불러왔을 때 최대 위치 오차는 0 m였습니다. 263번과 266번의 복구 영상은 고정 백업의 프레임을 SHA-256으로 검증한 뒤 각각 49·257프레임으로 재생성했습니다. 관제실 갤러리의 두 GIF와 미리보기 게시를 확인했습니다.

## 서버 간 재현 검증

보존된 NPZ·HDF5·수령증의 SHA-256, 제어 명령, 원본 프레임과 전이 경계는 정확 일치를 요구합니다. 서버마다 다시 계산하는 방향 벡터와 재구성의 회전각 진단값에는 절대 오차 `1e-12`만 허용합니다. 227번과 230번의 방향 벡터, 234번의 재구성 회전각, 265·268번의 조상 실행이 참조하는 R0 베이스 방향 비교를 이 기준으로 검증합니다. 회귀 테스트는 원본과 다른 방향·해시·자세를 거부하는 조건도 확인합니다.

마감 리비전에서 다음 시연을 시작하기 전에 새 호스트에서 복원 후 `verify`를 실행합니다. 데이터 다운로드가 완료돼도 원본과 저장 자세의 계보 검증이 끝날 때까지 채집은 대기합니다.

## 복원 후 재현과 후속 이동

고정 백업에서 QC 캡처 252건(새 환경 28건, 체크포인트 이어하기 224건), 종료 슬롯 254개, HDF5 524개의 SHA-256을 확인했습니다. 백업 기준 게시 대상은 종료 기록 270건과 GIF 252개였습니다. 12월 4일 원본 종료 기록은 위 집계와 고정 리비전에 남아 있습니다.

| 레인 | 실행 | 결과 | 검증 |
|---|---|---|---|
| 좌측 | 265번 · 261번 392전이에서 재현 | 48전이 완료 | 263번과 HDF5 행동 배열이 정확히 일치. 종료 시 두 베이스 위치 차이의 최댓값 0.344 mm |
| 우측 | 268번 · 264번 160전이에서 재현 | 256전이 완료 | 266번과 HDF5 행동 배열이 정확히 일치. 종료 시 두 베이스 위치 차이의 최댓값 0.276 mm |
| 좌측 | 267번 · 265번 종료 자세에서 R1 직진 | 40전이 · R1 정면 59.378 mm · 횡방향 편차 1.370 mm | R1 전진·후진 채널에만 양의 명령 |
| 우측 | 270번 · 268번 종료 자세에서 R0 후진 | 40전이 · R0 후진 43.892 mm | R0 전진·후진 채널에만 음의 명령 |

네 시연 모두 캡처 QC를 통과했고 종료 슬롯을 저장했습니다. 추가 이동은 각 차체의 정면 기준으로 수행했으며 첫 40전이에서 정착했습니다. [265번 GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#atlas-demo0265-a01) · [268번 GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#atlas-demo0268-a01) · [267번 GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#atlas-demo0267-a01) · [270번 GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#atlas-demo0270-a01)

복원 후 끝난 네 시연의 캡처와 종료 슬롯은 기존 비공개 우선 백업에 개별 복원용으로 저장했습니다. [265번](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/tree/d43175324bfadb967a0bf0190a9a167aba1969c3/priority/captures/atlas-demo0265-a01) · [268번](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/tree/d43175324bfadb967a0bf0190a9a167aba1969c3/priority/captures/atlas-demo0268-a01) · [267번](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/tree/d43175324bfadb967a0bf0190a9a167aba1969c3/priority/captures/atlas-demo0267-a01) · [270번](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/tree/d43175324bfadb967a0bf0190a9a167aba1969c3/priority/captures/atlas-demo0270-a01)

사용자가 요청한 연속 이동은 267번 종료점의 좌측 269번과 270번 종료점의 우측 272번에서 수행합니다. 각각 R1 직진과 R0 후진을 유지합니다. 정기 슬롯은 계속 저장하며, 슬롯 저장이나 영상 판독만으로 실행을 마감하지 않습니다.

좌측 269번은 추가 사용자 지시로 104전이에서 종료했고, 후속 좌측 271번의 출발에는 별도로 저장된 269번 **80전이 슬롯**을 선택했습니다. 271번은 R0 차체만 후진하도록 지정했습니다.

우측 272번은 추가 사용자 지시로 304전이에서 종료했습니다. 후속 우측 274번에는 272번 **200전이 슬롯**을 사용하고, 양쪽 차체와 R1을 고정한 채 R0 팔 높이만 낮춥니다.

우측 274번은 R0 하강을 104전이에서 종료했고 캡처 QC를 통과했습니다. 사용자 지시에 따라 후속 우측 276번은 274번 **80전이 저장 자세**에서 R0 팔 높이와 파지를 유지하며 차체만 후진합니다.

좌측 273번은 271번 **240전이 슬롯**에서 이어갑니다. 두 차체와 R1을 고정하고 R0 팔 높이만 낮춥니다.

우측 276번은 추가 사용자 지시로 136전이에서 종료했고 캡처 QC를 통과했습니다. 후속 우측 278번은 276번 **80전이 저장 자세**에서 양쪽 차체와 R1을 고정하고 R0 팔 높이만 낮춥니다.
