# 착의 실험과 백업을 조작 방식별로 찾기

[첫 제출 절차](README.md) · [기계 판독 색인](history.json) · [Studio 원본과 분할](studio.json) · [후속 실험](research.ko.md) · [세션별 보관함](../ARCHIVE.md)

**첫 BC 후보는 공식 체크포인트 3에서 수집한 Episode Studio 6건, 27,633전이다.** 버튼 5건과 채팅 지시 1건을 구분한다. 이전 수집은 파지·소매·가림·복구 가설을 검토하는 비교 자료로 둔다. 아래 수치는 2026년 12월 9일 마감까지 공개된 원장과 백업 확인서를 대조한 결과다. 이 색인을 만드는 과정에서 비공개 원본을 다시 내려받거나 훈련·평가하지 않았다.

## 무엇을 어디에 쓸까

| 행동 결정과 전달 방식 | 자료의 단위와 범위 | 첫 제출 및 후속 활용 |
| --- | --- | --- |
| 사람이 직접 버튼·수치 입력 | [Studio](#studio) 5건 27,361전이. 각 회차는 새 초기화, 마찰 0.5 | 우선 BC 후보. 원본 검사 후 에피소드 단위로 분할하고 동작별 재현을 확인한다. |
| 사람이 채팅으로 지시 | 같은 Studio에 1건 272전이 | 첫 분할에서 학습 후보로 표시했다. 입력 경로와 실제 적용 행동을 검토하고 버튼만 쓴 비교도 남긴다. |
| 키보드·초기 브라우저 조작 | [초기 사람 자료](#human) 원본 2,419전이와 별도 4회 수집 5,571전이 | 조작 UI, 파지·운반 순서, 데이터 변환 검증. 초기 기록에는 미완료 센서 변환이 있다. |
| 사람이 구간별로 고치고 Astra가 행동 결정 | [M1·B](#e-series) 새 145전이, [Pilot 1](#pilot) 1,655전이 | 교정 전후의 카메라와 실측 변화를 비교한다. 사람이 말한 방향과 모델이 낸 수치를 구분한다. |
| Astra 또는 Sol이 공개 관측으로 행동 결정 | [E 계열](#e-series), [Pilot](#pilot)의 새 초기화·분기, [Atlas](#atlas)의 초기 수집 | 픽업, 지지, 재파지, 소매 통과와 이탈을 비교한다. 모델·프롬프트·물리·출발 계보를 맞춘다. |
| 레인별 조작과 독립 판독, 운영자 지시·정착 | [Atlas](#atlas) 최종 원장 350회 종료, 292회 캡처 QC 통과 | 검토기와 조작기의 판정 차이, 중립 대기, 복원 오차, 실패 후 재시도를 분석한다. |
| 스크립트·규칙·무입력·연결·학습 경로 검사 | [초기 시험](#other), 실패 원본, 저장·복원 시험 | 형식과 코드 회귀 검사에 한정한다. |
| 공개 영상 판독, 음영·깊이 분석, 점수·감독 자료 | [판독 조건](#review), [연구·도구 기록](#other) | 프레임에 근거한 의미 라벨과 실패 분석에 쓴다. 외부 영상·판독 문장을 정답 행동으로 바꾸지 않는다. |

표의 행은 일부 겹친다. 예를 들어 Pilot 1은 사용자 교정 기록이면서 Pilot 45의 첫 회차다. 수집 묶음, 실행 시도, 에피소드, 행동 결정, 전이, 관측 경계는 단위가 다르다. 20 Hz의 전이 한 개는 0.05초다. 시작과 끝을 모두 담은 연속 영상은 전이 N개에 경계 N+1개다.

<a id="studio"></a>

## 사람의 직접 조작과 채팅 지시

[운영 화면과 저장 구조](../active/episode-studio.ko.md)에서 사람은 공개 카메라 5개와 두 로봇 상태를 본다. 버튼 방식은 로봇·축·방향·속도·지속 시간을 선택해 공식 제어 채널에 직접 전달한다. 초기 채팅 한 건은 마감표의 구분을 유지한다. 운영자가 시작·종료를 눌렀다는 사실만으로 조작 경로를 정하지 않는다.

| 에피소드 ID 앞부분 | 입력·화면 조건 | 전이 | 첫 분할 | 원본 근거 |
| --- | --- | ---: | --- | --- |
| `cd766e47` | 채팅 지시 | 272 | 학습 | [마감표](../archive/episode-studio-20261207-closeout.ko.md) |
| `1ce27285` | 버튼 직접 조작 | 757 | 학습 | [마감표](../archive/episode-studio-20261207-closeout.ko.md) |
| `ab07653b` | 버튼·손목 도식 | 3,664 | 학습 | [마감표](../archive/episode-studio-20261207-closeout.ko.md) |
| `95a32864` | 버튼·손목 도식 | 14,454 | 학습 | [마감과 백업](../archive/episode-studio-20261208-closeout.ko.md) |
| `c506fee1` | 버튼·손목 도식 | 3,494 | 검증 | [마감과 전수 검사](../archive/episode-studio-20261209-closeout.ko.md) |
| `14494157` | 버튼·손목 도식 | 4,992 | 학습 | [마감과 전수 검사](../archive/episode-studio-20261209-closeout.ko.md) |

[전체 ID·고정 리비전](studio.json)을 기준으로 [비공개 데이터셋](https://huggingface.co/datasets/leonayoon/phyrc-interactive-episodes-v1)의 `episodes/<id>/episode.json`과 `raw.tar`를 찾는다. 여섯 묶음의 보고 용량은 약 80.47 GB다. 마감 때 매니페스트와 원격 크기·SHA-256을 대조했다. 학습 전 [원본 검증 코드](../../participant/first_submission/stage.py)로 각 묶음의 체크섬·형상·행동과 관측의 대응·시간 및 종료 경계를 다시 검사한다. 저장 완료·백업 확인으로 소매나 목 통과, 학습 적합성까지 판단할 수 없다.

첫 분할은 학습 5건 24,139전이, 검증 1건 3,494전이다. 이 배분은 개발용이다. 채팅을 빼면 같은 검증 건을 유지한 버튼 학습 비교군은 4건 23,867전이다. 한 회차가 학습 전이의 약 60%를 차지하므로 회차별 결과도 남긴다. 초기화가 독립이어도 같은 배치를 반복할 수 있으므로 별도 배치의 폐루프 성능은 따로 측정한다.

<a id="human"></a>

## 키보드와 초기 브라우저 조작

- **키보드 형식 시험.** [원본 2,419전이](../project/sessions/20261023-clean-start.md) 중 센서 변환은 앞 364전이에서 중단됐다. 그중 실제 이동이 확인된 `[206,208)`, `[225,231)`, `[295,299)` 세 구간 12전이를 추출했다. [원본과 미완료 변환](https://huggingface.co/datasets/leonayoon/phyrc-2027-phase1-data/tree/32fc6d21c5d358caefd17c6aadfc4f25a843e368/captures/20261023-human-source) · [파생 표본](https://huggingface.co/datasets/leonayoon/phyrc-2027-phase1-data/tree/c31241f626c4cbf02c2bd69a10f70a3841fa58a3/samples/20261023-human-motion-format-test). 12전이는 원본에 포함된 형식 검증용이다.
- **고정 연습 배치에서 양팔 파지·들기·운반.** [사람 수집 4회, 6에피소드, 5,571전이](../project/END_20261026.ko.md)에 [wide 727전이](../project/sessions/20261026-wide-raw-check.json), [대표 run 2,225전이](../project/DEMO_20261026.ko.md), 마지막 UI 1,851전이가 포함된다. 대표 영상 33.08초는 시뮬레이션 111.25초의 배속 편집본이다. [고정 백업](https://huggingface.co/datasets/leonayoon/phyrc-2027-phase1-data/tree/a1ff58063799279af1a80226a77330063dc0d4d8/sessions/20261026-final)은 정상 수집 4개, 메모리 부족으로 끊긴 원본 1개, 무입력 성능 시험 2개를 함께 보존했다. [검사 기록](../project/sessions/20261026-final-preservation.json)의 전체 RGB-D 학습 변환은 미완료다.
- **서버·UI 시험.** [L40S 원장](../project/sessions/20261103-runtime-summary.json)의 966전이는 사람 UI 연결 연습이다. 40·887전이는 중립 진단이다. [A10의 265전이](../project/sessions/20261103-a10-to-l40s.ko.md)는 영상 노이즈가 있던 규칙 기반 텍스트 조작이다. 당시 기록은 호스트 로컬 보존까지다. 원격 복구 가능 수량에 넣지 않는다.

<a id="e-series"></a>

## Astra가 선택한 행동과 사람의 교정

[E00–E36 영상과 시도별 부모](../EPISODES.md)에서 번호를 찾고 [출발점 원장](../collection/catalog/catalog.v1.json)의 `source_group`, 직접 부모, 계획한 재생 길이와 실제 완료 길이를 대조한다. 이 원장은 E 외에도 연결 시험·슬롯 준비·교정을 포함한다. 실행 47개, 출발점 22개, 방법 29종, 시도 49개 중 계획 3개다. 슬롯 준비 실행 하나에는 대응하는 시도 행이 없다. [조회 안내](../collection/catalog/TOOL_GUIDE.ko.md) · [당시 actor 입력과 기록](../ASTRA.md)

| 계통 | 남은 증거와 활용 |
| --- | --- |
| E00, E04–07 | 접근, 닫기, 유지 시간, 두 로봇 공동 운반. E05에서 첫 픽업 5점, E06은 E05의 253개 행동을 재생했다. E04·05·07의 이전 실행 링크는 개발 순서이고 실제 시작은 새 환경이다. |
| E07 → E10–27 | 같은 출발 행동을 재사용하며 RGB 이력, 손목 깊이, 정착, 지지 팔, 열기·재닫기, 접근면을 바꿨다. E25→27과 E18→26을 다른 분기로 읽는다. [분기 근거](../collection/catalog/README.ko.md) |
| E28 → E29–36 | 새 초기화에서 측면 파지·가운데 파지·손목 접근을 비교했다. E35와 E36은 각각 E34의 723·835전이에서 갈라졌다. E36은 835 재생 + 모델 50 + 정착 48 = 933전이다. 픽업 5점은 재생에서 얻었고 신규 착의 득점은 0이다. [통합 검토](../reports/20261114-e36-integrated-review/README.ko.md) |
| E01–03, E08·09·32 | E01·03은 연결 시험, E02는 프로토콜 실패, E08은 시작 실패다. E09 141전이와 E32 758전이는 원본 QC 실패로 진단만 한다. E09는 재생 목표 700, 카탈로그 완료 120, 영상 설명 140으로 기록 범위가 달라 신규 길이를 계산하지 않는다. E37–39는 취소됐다. |
| 슬롯 준비 → M1 → B | [E36 재생 후 검증](../collection/reviews/20261116-checkpoint-validation.ko.md)의 준비 934전이와 복원 1전이는 기술 시험이다. 같은 슬롯에서 M1은 사용자 방향 교정과 Astra의 38개 조작에 120전이, B는 앞 110전이를 재생한 뒤 9개 조작에 25전이를 더했다. [47개 새 조작과 실제 변위](../collection/reviews/20261116-user-guided-movement-ledger.ko.md) · [HOLD별 화면](../collection/user-reviews/) · [피드백](../collection/feedback/) |

E번호 중 과제 시연 33개에서 원본 QC를 통과한 31개는 전체 24,296전이다. 이 중 재생 16,095전이를 빼면 8,201전이가 남는다. 정착과 종료 중립까지 포함한 길이다. M1·B의 기록 255전이와 신규 145전이는 별도다. B에서 R1 명령이 0이어도 실제 R1이 움직였다. 명령·실측·접촉 판단을 서로 대체하지 않는다. 이 시기의 마찰은 각 코드와 reset 근거를 확인하고 후대의 0.35 또는 현행 0.5를 일괄 부여하지 않는다.

<a id="pilot"></a>

## Pilot 45에서 비교할 행동

[번호별 갤러리](../gallery/pilot45/README.ko.md)의 G1은 총 45개 번호다. 대표 영상은 43개, 관측 경계 40,191개로 전이 40,148개에 해당한다. 이 중 39번 163전이를 제외하면 정상 대표 42개에 39,985전이, 공통 행동 재생을 뺀 길이는 23,184전이다. 동일 시드·복원 분기는 계속 같은 계보로 다룬다. 별도 시도인 7 Max와 18 추가 시도는 이 합계에 없다.

| 비교 | 조작 조건과 해석 | 실행·원본 근거 |
| --- | --- | --- |
| 1–6 | 1은 사용자 피드백과 Astra, 2–6은 Astra 자율 조작이다. 종료 요청은 방향 교정과 달리 기록한다. 같은 시드 43, 테이블 2, 마찰 0.35다. 2는 한 팔 우선, 3은 양팔 우선, 5는 카메라 설명, 6은 손목 접근 동작을 짧게 했다. | [1–3 평가](../active/20261123-demonstrations.ko.md) · [4–6 실측](../active/20261124-series-results.json) · [구간별 실패 분석](../active/guided-retrospective.json) |
| 7–18 | Sol 7 Max는 14전이와 세 번의 시간 초과가 남았다. 대표 7 Ultra는 새 초기화에서 988전이다. 지지·재파지·오른손 쪽 접근을 분기했다. 16의 원본 ID에는 `demo15`가 들어간다. 별도 18 우측 전용 시도는 0전이다. | [7–13](../active/20261124-demo7-13-closeout.ko.md) · [14–18](../active/20261125-demo14-18-closeout.ko.md) · [1–18 영수증](../active/20261125-demo1-18-private-backup.json) |
| 19–25 | 20은 13의 419전이에서 출발해 4,440전이까지 진행했다. 21·24·25는 20의 1,300전이, 22·23은 21의 1,500전이에서 분기했다. 25의 바깥 접힘 재파지 직후 같은 천의 동행을 비교한다. | [19–23](../active/20261126-demo19-23-closeout.ko.md) · [24–25](../active/20261126-demo24-25-closeout.ko.md) · [19–23 영수증](../active/20261126-demo19-23-private-backup.json) · [24–25 영수증](../active/20261126-demo24-25-private-backup.json) |
| 26–32 | 26·27은 25의 2,346전이를 재생했다. 28은 25의 1,200전이 슬롯을 복원해 새 0에서 시작했다. 29–32는 28의 종료 슬롯에서 시작한다. 단독·동시 운영 속도도 비교했다. | [분기와 검증](../active/20261126-demo26-32-handoff.ko.md) · [처리 시간](../active/20261126-demo28-concurrency.ko.md) · [영수증](../active/20261126-demo26-32-private-backup.json) |
| 33–45 | 33·34는 계획이다. Sol 35·36은 25의 같은 슬롯을 사용했다. 37→39·41, 38→40→43·44와 38→42→45는 지지·시야 비교다. 39는 중단돼 종료 슬롯이 없다. | [35·36 영수증](../active/20261127-demo35-36-private-backup.json) · [37–45 출발점과 결과](../gallery/README.md#results-and-analysis) · [35–45 영상 출처](../gallery/20261127-demo37-45-videos/provenance.json) |

Pilot 2는 161전이에서 픽업, 661에서 첫 소매와 반대 어깨, 698에서 왼 위팔까지 누적 20/50을 받았다. 나중에 위팔 덮임을 잃었고 `success=false`다. [Pilot 25](../active/20261126-demo25-27-analysis.ko.md)는 두 팔꿈치 부근의 시각 비교 기준이다. 영상에서 손끝과 소매 출구는 가려졌다. 로컬 평가에서 인정한 항목은 픽업 5/50이다. 이 두 실행은 학습 정책의 공식 제출 성적을 나타내지 않는다.

<a id="atlas"></a>

## Atlas에서 새 출발·행동 재생·슬롯 복원을 비교하기

[그룹과 운영 이력](../archive/atlas-collection-history.ko.md)에서 Pilot은 G1이다. Atlas의 번호는 Pilot과 별도로 시작한다. `atlas-demo0033-a03`에서 33은 시연 번호, 03은 시도 번호다. 왼쪽과 오른쪽 레인은 독립 시뮬레이터이며 각 레인에 R0·R1이 모두 있다.

| 실험 조건 | 구별할 근거 |
| --- | --- |
| G2 · Astra의 새 테이블, 복원 연습 | [새 테이블 출발 23건](../active/20261130-atlas-review.ko.md)은 QC 4,170전이, 0점 11회, 픽업 5점 12회, 독립 판독 첫 손목 정착 0회다. 이후 21·24 재시도와 23·25·26 등은 다른 실행 ID다. G2에는 슬롯 시험도 포함된다. |
| G3 · 33–70, 레인별 출발 비교 | [Astra 비교](../active/20261201-atlas-review.ko.md)에서 33은 26의 239전이까지 행동을 재생했고 34는 26의 203전이 슬롯을 열었다. 39의 원본 종료 슬롯과 40의 재현 슬롯도 구분한다. [Sol 후속](../active/20261202-atlas-review.ko.md)에서 59·60은 0전이 시도 후 재시도했다. 69·70에서 운영자가 판단한 팔꿈치 덮임은 별도 라벨이다. |
| G4 · 71–78, G5 · 79 이후 | [한 팔씩 재파지와 머리 위 유도](../active/20261202-atlas-review.ko.md)를 시험했다. 107은 활성 2 + 중립 238, 108은 활성 2 + 중립 210전이다. 조작과 독립 판독에 Sol Ultra가 지정됐다. 모델 호출 횟수나 전체 전이를 활성 명령 수로 간주하면 중립 구간의 영향이 커진다. |
| 지정 자세·재현·정착 | [179의 보존 슬롯은 40, 실제 종료는 64](../active/20261203-atlas-review.ko.md)다. [265·268에서 앞선 행동 배열을 재현](../active/20261204-atlas-review.ko.md)해도 종료 차체 위치가 각각 최대 0.344·0.276 mm 달랐다. 슬롯 번호와 실제 복원 장면을 모두 확인한다. |
| 운영자 지시와 경로 보류 | [295@52·304@102](../active/atlas-recovery-20261205.md)에서 이어진 [마지막 7회](../archive/atlas-collection-history.ko.md#2026년-12월-7일-복원-후-시연) 중 5회가 캡처 QC를 통과했다. 301·312는 천 가림으로 명령을 보류한 출발 관측뿐이다. 7회 모두 공식 평가값은 `null`이다. |

[이어하기 출발 설정](../../participant/ops/atlas_branch_campaign.py)의 229개 항목을 색인 `atlas_guidance_starts`에 따로 두었다. `previous`는 직전 실행, `donor`는 실제 지정한 슬롯의 원본이다. 265는 직전 263 대신 261의 392전이를 택했다. 98의 부모 96-a02는 로컬 슬롯 76과 누적 화면 표시 120이 다르다. `operator_note`는 설정에서 피드백 ID를 찾았다는 뜻이다. 이 설정만으로 실행·조작 개입·QC 통과를 확정하지 않는다.

**마지막 7회 전이 수에 불일치가 있다.** 마감 본문은 300전이지만 표의 실행별 합은 256 + 4 + 4 + 12 + 12 + 0 + 0 = 288전이다. 색인에 두 값을 보존했다. 고정 원장의 해당 실행과 결과 보고서를 대조하기 전에는 이 수치를 학습량 합계에 넣지 않는다.

최종 [비공개 Atlas 원장](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/d9264e8cc2f5890b8a9cd196eca303a4535a0b3d/output/atlas/campaign.json)은 종료 350건, 캡처 QC 통과 292건이다. 나머지 58건에는 출발 관측, 중단, 기술 문제 등이 섞여 있어 착의 실패율을 계산할 분모로 쓸 수 없다. 이전 고정본의 누적 수치 214/176 → 302/252 → 343/287 → 중간 346/290 → 최종 350/292를 합산하지 않는다. [검증 목록](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/d9264e8cc2f5890b8a9cd196eca303a4535a0b3d/snapshot.json)의 41,891은 파일 항목 수다.

<a id="review"></a>

## 판독 조건과 학습 경계

1. **누가 행동을 정했는지** 기록한다. 사람의 직접 조작, 자연어로 제시한 목표, 모델이 결정한 명령, 제어기가 보낸 정착 중립, 부모 행동 재생과 실제 적용한 행동을 구분한다. 운영자가 종료만 요청한 경우는 방향 개입과 구분한다. 조작 모델과 검토 모델의 이름·추론 강도는 각각 확인한다. 설정값이 있어도 0회 호출일 수 있다.
2. **무엇을 보았는지** 연결한다. 관측 ID와 프레임 해시로 동작 전·직후·정착 후를 맞춘다. 지정 카메라는 overview, 두 로봇의 head·wrist다. [표시 화면](../gallery/ROBOT_LAYOUT.ko.md)은 왼쪽 R1, 오른쪽 R0이지만 [행동 배열](../../config/policy_interface.json)은 R0, R1 순서의 `float32 (2, 9)`다. 가려진 소매 출구와 손끝은 미확인으로 남긴다. 같은 주름이 집게를 따라가는지, 손이 옷 안쪽으로 들어갔는지, 실제 소매가 손목을 둘렀는지 따로 본다.
3. **독립 판독과 평가를 분리한다.** [보관 영상 4건의 판독 시험](../active/atlas-pilot-review-20261130.json)은 새 Astra Ultra 세션마다 공개 5분할 프레임 세 장과 예측 하나만 보여 주고 시연 번호·actor 결론·점수·참고 라벨을 가렸다. 44 이탈, 45 미확인, 26 유지, 2 미확인이다. 2의 661전이 득점과 664의 미확인은 질문과 경계가 다르다. 이 표본으로 판독 정확도를 추정하지 않는다. [실시간 절차](../active/atlas-rapid-review.ko.md)와 [사용자 피드백 처리](../../participant/ops/atlas_visual_feedback.py)를 참조한다.
4. **검증 상태를 분리한다.** 백업 무결성, 캡처 완결과 전수 QC, 시각 단계, 로컬 평가 유효성·항목별 득점·최종 `success`, 학습 승인을 각자 확인한다. 누적 원점수와 최종 동시 유지 조건은 [평가표](../competition/EVALUATION.md)에 따른다. 채점에서 제외한 복원 시도에는 0점 대신 미평가를 남긴다.
5. **학습에 들어갈 범위를 고른다.** 같은 부모의 분기, 인접 클립, 영상 파생본과 양쪽 레인이 공유하는 출발점을 같은 분할에 둔다. `[0, replay)`는 재사용 행동이다. 이후에도 중립·정착·오조작을 따로 검토한다. 근사 슬롯은 정착 뒤 0부터 센다. [정책 데이터](../competition/DATA.md)에서 허용 입력과 실제 적용 행동만 사용한다. 감독 전용 audit, 평가·점수, seed, 내부 천·접촉 상태, 자유 시점은 정책 입력이나 행동 정답에서 제외한다. [공식 규칙](../competition/RULES.md)
6. **RL에는 별도 보상 근거가 필요하다.** [초기 Atlas 11회](../active/atlas-rapid-review.ko.md)의 정책 HDF5에 들어 있는 보상 1,445개는 전부 BC용 0 자리표시자다. 후속 연구에서는 현행 물리로 새 실행을 수집하고 유효한 평가와 새 행동의 대응을 확인한다. 재생 중 받은 점수를 새 분기의 보상으로 다시 주지 않는다. [교정·초기화·잔차 RL 비교](research.ko.md)

<a id="other"></a>

## 학습 경로 검사와 오프라인 연구

[초기 실행 원장](../../experiments/index.csv)의 [설치·기록·학습·실행 시험](../project/sessions/20261022-bootstrap.md)은 제한된 스크립트 3회 × 21전이로 π0.5 LoRA 30스텝을 돌렸다. 초기 WebRTC 종료 오류가 난 25전이 기록은 불완전하다. [과거 모델 상태](https://huggingface.co/leonayoon/phyrc-2027-phase1-pi05/commit/cadbc22798387e4217497f61a196a801854853b2)와 [당시 패키지](https://huggingface.co/leonayoon/phyrc-2027-phase1-pi05/tree/1ff737e560e7f4b2c9a29534ff4f907dc01a6a98/submissions)는 재현 근거다. 짧은 디버그 실행은 0점이고 900초 자체 점검 두 번은 각각 259·[1,460 행동](../project/sessions/20261023-clean-start.md)에서 중단됐다. 이 기록에서 유효한 최종 점수나 제출 완료를 확인할 수 없다.

[공개 관측·깊이·행동 인코딩 실험](../collection/experiments/), [공식 데모 전 구간 판독](../collection/research/2026-11-19-official-demo-full-review.ko.md), [연구·후보 패치](../collection/research/), [명령과 실제 움직임 분석](../MECHANISMS.ko.md), [성능 측정](../project/performance/)은 가설과 검토 방법을 찾는 자료다. 오프라인 분석과 실제 actor가 그때 받은 관측은 [실행별 기록](../collection/attempts/)을 기준으로 구별한다.

## 색인 확인과 원본 찾기

[생성 코드](../../participant/first_submission/history.py)는 저장소에서 공개한 자료만 읽는다. 저장소 루트에서 아래 명령을 실행한다. `--check`는 공개 색인의 재현성만 검사한다. 원본 문서와 수동 계보 매핑을 함께 검토한 뒤 `--write`로 갱신한다.

```bash
python -m participant.first_submission.history --check
python - <<'PY'
import json
from pathlib import Path
index = json.loads(Path("docs/first-submission/history.json").read_text())
for key, field, value in [("catalog_records", "label", "E36"), ("pilot", "number", 25),
                          ("atlas_public_subset", "id", "atlas-demo0033-a03")]:
    row = next(r for r in index[key] if r.get(field) == value)
    print(row)
    if row.get("receipt"):
        print(next(r for r in index["receipts"] if r["source"] == row["receipt"]))
PY
```

- `catalog_records`는 원장 47개와 별도 프로토콜 시험 E02다. 계획 3개는 `catalog_plans`에 있다. `catalog_parent`는 개발상 이전 실행을 포함하므로 `replay_target`, `replay_completed`와 함께 본다. `new`는 완결한 과제 시연에서 공통 재생을 뺀 길이다.
- `pilot`은 대표 번호, `pilot_other_attempts`는 7 Max와 18 추가 중단이다. `boundary`는 부모 위치다. `start=slot`일 때 자식의 기록에서 이를 다시 차감하지 않는다. 37–45는 공개 영상·검증표에 연결하고 해당 공개 근거에서 확인되지 않는 원본 실행 ID와 회차별 영수증은 `null`로 둔다.
- `receipts`는 [비공개 E·Pilot 저장소](https://huggingface.co/datasets/leonayoon/phyrc-2027-phase1-private-backup/tree/4e28a9cf9eac571db16829ad45e71a9d28b8f165/sessions)의 초기·교정·보조 연구 확인서 40개, Pilot 묶음 8개와 인계 확인서 1개다. 누적본과 연구 자료가 섞여 있다. 회차별 `receipt → revision → runs[].run_id → archive.path/bytes/sha256` 순서로 찾는다. 초기 단일 묶음은 색인의 `path/bytes/sha256`을 쓴다. [복원·해시 절차](../OPERATIONS.md) · [초기 통합 묶음](../project/sessions/20261106-remote-backup-verification.json). 개별 참조가 없는 실행은 묶음 내부 매니페스트를 확인한다.
- `hf_links`는 초기 데이터·모델·인계·Atlas의 고정 리비전과 출처다. Git 소스 커밋, HF 리비전, 파일 SHA-256은 서로 다른 식별자다. `atlas_public_subset`은 공개 표와 마감 기록에서 ID와 전이 수를 대조한 121개 시도만 담았다. 빠진 시도의 결과나 모델을 추정하지 않는다.

전체 Atlas 실행을 대조할 때는 접근 권한이 있는 계정으로 아래 메타데이터 두 개만 받는다. 동일한 고정본의 매니페스트와 원장 크기·해시, 종료·QC 수, ID 중복 여부를 검사한다. 출력도 비공개로 보관한다. 이 검사는 나머지 원본 파일을 검증하지 않는다.

```bash
python - <<'PY'
import json
from pathlib import Path
from huggingface_hub import HfApi
pin = json.loads(Path("docs/first-submission/history.json").read_text())["atlas"]
api = HfApi()
for path in (pin["snapshot"], pin["ledger"]):
    api.hf_hub_download(pin["repo"], path, repo_type="dataset", revision=pin["revision"],
                        local_dir="output/atlas-index")
PY
python -m participant.first_submission.history --atlas output/atlas-index \
  > output/atlas-index/attempts.json
```

필요한 ID만 골라 초기 캡처는 `runs/<run_id>/capture.tar.gz`, 이어하기는 `output/atlas-continuations/<run_id>/`에서 찾는다. 실제 사용 전에 [백업 검증 코드](../../scripts/atlas_backup.py)와 원장으로 크기·해시·검증 상태를 대조한다. 원본, 운영 DB, 인증 자료와 복원 산출물은 공개 저장소에 넣지 않는다.
