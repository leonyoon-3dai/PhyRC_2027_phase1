# Codex 실행 인계

최신 수집 기록은 PhyRC Dressing Atlas입니다. 12월 2일 G5의 107·108번은 조작과 독립 판독에 GPT‑6.2 Sol Ultra를 사용했고 각각 신규 240·212전이에서 종료했습니다. G4는 71–78번이며 G5는 79번부터입니다. 좌우 시작점과 승계 결과는 campaign 원장을 따릅니다. 같은 서버의 서비스 상태를 먼저 확인하고 원장과 단일 제어원을 유지합니다. 과거 1–45와 당시 실행 지시는 PhyRC Dressing Pilot 45에 해당합니다. [12월 2일 마감](docs/active/20261202-atlas-review.ko.md) · [백업과 재개](docs/active/atlas-server.ko.md) · [관제실](docs/active/atlas-observatory.ko.md)

새 Brev 서버에서 이 저장소 주소만 전달받으면 관제실의 마감 기록과 클린 서버 절차를 먼저 읽는다. 이력이 없는 호스트는 저장소 루트에서 `python3 participant/ops/atlas_clean_server.py`로 준비하고, 기존 수집 호스트는 수집 상태부터 확인한다. 개인 계정 인증이 필요할 때만 사용자에게 안내한다. 12월 2일 수집은 마감됐다. 다음 시연 후보는 검토용이며 새 수집은 사용자가 출발점과 방법을 승인한 뒤 시작한다. [관제실의 마감 기록](docs/active/atlas-mobile.ko.md) · [클린 서버 절차](docs/active/atlas-server.ko.md) · [정착·재사용 증거와 승격 기준](docs/active/20261130-atlas-review.ko.md#다음-수집의-스킬하네스-점검)

클린 서버 복원·재개 시 조작과 독립 영상 판독은 두 레인 모두 GPT‑6.2 Sol Ultra(`gpt-6.2-sol`, `ultra`)를 적용하고, 현재 시연 원장에서 두 역할의 모델과 추론 강도를 각각 확인한다. 복원·로그인·재개 진입점은 Hugging Face CLI를 사용자 명령 경로에 자동으로 준비한다. 일반 터미널에서 `hf auth login --help`로 확인하고, 인증이 필요하면 `hf auth login`을 사용한다. [클린 서버 기본 설정](docs/active/atlas-server.ko.md#사용자가-재개를-요청했을-때)

저장소 첫 화면은 외부 독자를 위한 챌린지 소개와 공개 영상·연구 자료 중심으로 유지한다. README의 회차별 진행 상황과 다음 수집 계획은 기존 `## Dressing Atlas collection` 섹션에만 누적한다. 상단 수집 운영 메뉴는 [관제실](docs/active/atlas-mobile.ko.md) 버튼 하나로 묶는다. 상세 실험 기록과 실패 분석은 한국어 근거 문서로 연결한다.

## 필요한 파일만 읽기

| 지금 할 일 | 읽을 파일 |
|---|---|
| 가장 최근 종료 전이, 출발점과 다음 시연 후보 | [12월 2일 Atlas 마감과 다음 시연 검토](docs/active/20261202-atlas-review.ko.md) |
| 시연 33·34 동시 실행, 브라우저 주소 전달, 성능 점검 | [동시 실행 기록](docs/active/20261127-demo33-34-plan.ko.md) |
| 시작점·목표·실행 여부 확인 | [12월 3일 인계](docs/active/20261202-atlas-review.ko.md) · [새 서버 준비](docs/active/atlas-server.ko.md) |
| Pilot 37–45 종료 결과와 당시 다음 시연 | [시연 37–45 결과](docs/gallery/README.md#시연-분석) · [당시 다음 수집 계획](docs/gallery/20261127-demo44-45-branches/README.md#next-collection) |
| 움직임·의미 라벨·득점 판정 선택 | [실험 계획](docs/active/experiment.md) |
| 클립 게시, HOLD, 웹 피드백, QC·데이터 내보내기 | [수집 절차](docs/active/collection.md) |
| 시연 25·26의 BC·RL·RSI 학습, GPU 배치, 공식 평가 준비 | [50점 착의 정책 연구](docs/active/20261126-dressing-policy-research.ko.md) |
| 물리 변경·공식 점수 확인 | [공식 변경](docs/active/upstream.md), [정책 계약](config/policy_interface.json) |
| 특정 슬롯, 원본, 이전 실패 또는 백업 요청 | [보관 목차](docs/ARCHIVE.md)에서 해당 항목만 연다. 보관 문서의 당시 실행 지시는 이력이다. |

## Pilot 45 당시의 수집 방식

- 활성 경로는 `participant.collection.codex_client`의 구간 검토 모드와 격리된 `exec` actor다. 시연 7–13 본 실행은 `gpt-6.2-sol`의 `ultra`를 사용했다. 다음 모델과 시작점은 사용자 지시를 따르고, 연결 실패는 그대로 기록한다. 한 환경에는 제어원 하나만 둔다.
- 새 시연은 고유 run ID를 사용한다. 새 reset 또는 사용자가 지정한 근사 체크포인트의 복원·정착 후에는 0전이부터 센다. 행동 재생 분기는 종료·전수 검증된 원본의 허용 행동을 지정 전이까지 실행한다. 슬롯 복원은 로컬 연구와 훈련 초기화에 사용한다. 분기마다 실제 카메라 장면을 다시 판정하고 새 행동 범위를 명시한다. 연습 배치는 평균 수평 거리가 최소인 두 테이블 중 인덱스 2(+X 중앙)와 시드 43이다. 실제 reset에서 인덱스와 셔츠–마네킹 정적·동적 마찰 0.35를 검사한다.
- 새 GPT 단독 실행에는 `--gpt-only --segment-review-dir output/segment-review`를 사용한다. 일반 모드의 행동 상한은 20전이다. 시연 5에서는 카메라 설명을, 시연 6에서는 카메라 설명과 `--gentle-wrist-dressing`을 사용했다. 후자는 운반·착의·복구 단계에서 최대 4전이, 준비·접근·파지·들기에서 최대 8전이 후 다시 관측한다. 종료 조건은 감독이 확인한 공식 50점 또는 사용자 피드백이다. [수집과 개입](docs/active/collection.md)
- 시연 30부터 변경 지시가 있을 때까지, 손목 걸침과 안정된 파지, 이동 경로가 영상에서 확인되면 행동당 12–20전이를 기본으로 하여 팔꿈치와 어깨 쪽으로 적극 진행한다. 새 파지나 접촉·장력·가림이 불확실할 때는 짧게 확인하고, 조건을 다시 확인한 뒤 긴 동작을 재개한다.
- 일상 수집에는 라이브 스트림, README 변경·push, 전체 이력 재분석이 필요하지 않다. 새 실행 중 생성물은 서버의 `output/`에 쓴다. 연결이 끊기면 감독과 collector의 실제 상태를 먼저 확인하고 이미 전송한 행동을 중복 적용하지 않는다.

## 관측과 기록

- actor와 영상 리뷰는 지정 공개 카메라와 허용된 관측만 사용한다. 점수·평가 원본·audit·seed·자유 시점·내부 천 기하는 감독 영역에 둔다. 사용자 수정문은 화면에서 관찰한 조작 목표로 작성한다. 공식 물리·행동·평가 조건을 적용한다. [공식 규칙](docs/competition/RULES.md)
- 표시 순서는 왼쪽 R1, 오른쪽 R0, 위 head, 아래 wrist다. 원본 데이터와 행동 행은 R0, R1이다. `float32 (2,9)`, 20 Hz 정책·60 Hz 제어·240 Hz 물리를 유지한다.
- 단계의 성공과 점수, `success`, 기술 QC, 학습 승인에는 각각의 근거를 남긴다. 가려진 움직임은 불확실로 기록한다. 같은 실행의 인접 구간은 같은 데이터 분할에 둔다. 초기 시드가 같은 반복은 별도로 표시하고 다른 배치로 일반화한 결과와 구분한다.
- 실제 결과를 쓰기 전 선택한 run의 평가 유효성·항목별 점수·HDF5 전수 QC를 확인한다. 종료한 원본·분기·인증정보를 덮어쓰거나 공개하지 않는다. 검토 영상과 라벨은 비공개 원본에 연결하고, GPU·모델을 실행한 범위와 CPU 검증을 명시한다.
