# 11/30 실험 내용 정리

2026년 11월 30일 · PhyRC Dressing Atlas · 한국시간(KST)

오늘의 질문은 **초기 테이블에서 양쪽 손목과 팔꿈치를 안정적으로 덮을 수 있는가, 그리고 한 회차에서 확인한 동작이 다음 회차를 더 빠르고 정확하게 만드는가**입니다. 기준 영상은 Pilot 25입니다. 25번은 이전 행동 1,300전이에서 이어진 회차였고, R0가 옷을 지지하는 동안 R1이 가장자리를 다시 잡아 전완을 따라 옮겼습니다. 영상의 팔 덮임, 실제 소매 통과, 평가기의 득점은 각각 확인합니다. [Pilot 25 전체 영상](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/?demo=25#videos) · [좌우 관제실](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/) · [종료 시연 갤러리](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/)

## 오늘 마감 결과

**새 테이블에서 출발한 Atlas 시연 23개, 총 4,170전이가 종료 검증을 통과했습니다.** 전체 점수 분포는 0점 11회, 5점 12회입니다. 새 수집 규칙을 적용한 15–22번과 24번 9회에서는 0점 2회, 5점 7회였습니다. 공식 점수를 얻은 항목은 픽업 7회였습니다. 첫 소매, 두 번째 소매, 반대 어깨, 양쪽 위팔, 목, 앞면 방향은 모두 0회였습니다. 독립 영상 검증에서 첫 손목 정착 0회, 양 팔꿈치 정착 0회, 공식 50점과 착의 성공 동시 달성 0회였습니다. [공식 항목 정의](../competition/EVALUATION.md) · [검증된 회차별 결과](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/campaign.json)

오른쪽 24번은 운영자가 영상에서 두 로봇이 겹쳐 보인다고 판단해 15:44 KST에 277스텝에서 마감했습니다. 왼쪽 21번도 이후 사용자가 전체 마감을 요청해 15:48 KST에 218스텝에서 마쳤습니다. 갤러리에는 0스텝을 포함해 24번 278프레임과 21번 219프레임을 보존했습니다. 23번은 실행하지 않았습니다. 대기 중인 재시도는 오늘 회차 수에서 제외했습니다. [24번 마지막 장면](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-24) · [21번 마지막 장면](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-21)

## 회차별 고화질 영상과 결과

GPU 서버를 종료한 뒤에도 비공개 갤러리의 GIF는 그대로 열립니다. 다운로드본의 23개 시연, 총 4,193프레임을 담은 전체 GIF는 인터넷 연결을 끈 모바일 브라우저에서도 열리는 것을 확인했습니다. 인터넷 없이 보는 경우에는 미리 ZIP을 내려받아 압축을 풀고 `index.html`을 여세요. [11/30 오프라인 갤러리 ZIP](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/resolve/gallery-2026-11-30/exports/2026-11-30/atlas-offline-gallery.zip?download=true)

**GIF**는 본인 계정으로 여는 768×552, 20 Hz 5분할 원본입니다. 첫 관측인 0스텝부터 마지막 관측까지 모두 들어갑니다. **카드**에서는 마지막 영상 관측, 초기 조건, 종료 사유, 소요 시간과 MP4를 함께 봅니다. 표의 시드는 리셋 뒤에 확인한 실제 값이며, 시간은 각 레인의 시작부터 마감까지입니다.

<!-- runs-start -->
기준 시각 15:50 KST · 종료 23개 시도. 두 레인의 시간은 겹칠 수 있습니다.

| 회차 · 레인 | 시작 KST · 시드 | 이번 방법 | 마지막 스텝 · 경과 | 최고 확인 단계¹ | 종료 사유 | 점수 / 50 | 영상 |
|---|---|---|---|---|---|---:|---|
| 24 · 오른쪽 | 15:03 · 26385 | [첫 운반 최대 20스텝](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0024-a01/task.txt) | 277 · 40분 22초 | 입구 유지 | 운영자 종료 | 5 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0024-a01-9fddf0e7dfc3fbf4.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-24) |
| 22 · 오른쪽 | 14:51 · 22288 | [첫 운반 최대 20스텝](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0022-a01/task.txt) | 106 · 12분 23초 | 집게 정렬 | 복구 시도 소진 | 0 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0022-a01-7151e80e95a260bc.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-22) |
| 21 · 왼쪽 | 15:16 · 22288 | [첫 운반 최대 5스텝](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0021-a01/task.txt) | 218 · 32분 14초 | 손 앞 운반 | 계획된 수집 중단 | 5 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0021-a01-dbb7fd299631b464.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-21) |
| 20 · 오른쪽 | 14:23 · 18207 | [첫 운반 최대 5스텝](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0020-a01/task.txt) | 225 · 27분 34초 | 입구 유지 | 복구 시도 소진 | 5 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0020-a01-b5c1e6a22c4a9130.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-20) |
| 19 · 왼쪽 | 14:48 · 18207 | [첫 운반 최대 20스텝](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0019-a01/task.txt) | 227 · 28분 08초 | 양측 지지 | 복구 시도 소진 | 5 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0019-a01-c45c8888a95fdbc3.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-19) |
| 18 · 오른쪽 | 13:36 · 435 | [첫 운반 최대 20스텝](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0018-a01/task.txt) | 320 · 46분 55초 | 손 앞 운반 | 전이 상한 도달 | 5 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0018-a01-263df1f3f19724f7.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-18) |
| 17 · 왼쪽 | 14:19 · 435 | [첫 운반 최대 5스텝](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0017-a01/task.txt) | 228 · 28분 15초 | 입구 유지 | 복구 시도 소진 | 5 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0017-a01-cdeafecb7ce4513e.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-17) |
| 16 · 오른쪽 | 13:24 · 240 | [첫 운반 최대 5스텝](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0016-a01/task.txt) | 106 · 11분 55초 | 집게 정렬 | 복구 시도 소진 | 0 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0016-a01-86786cdbe0eec3ce.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-16) |
| 15 · 왼쪽 | 13:45 · 240 | [첫 운반 최대 20스텝](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0015-a01/task.txt) | 245 · 33분 40초 | 손 앞 운반 | 복구 시도 소진 | 5 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0015-a01-ccfa7539ee08173f.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-15) |
| 14 · 오른쪽 | 12:42 · 531 | [입구 확인 후 운반](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0014-a01/task.txt) | 282 · 38분 30초 | 손 앞 운반 | 복구 시도 소진 | 5 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0014-a01-4028daf269feae0e.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-14) |
| 13 · 왼쪽 | 13:07 · 531 | [양측 지지 후 바로 운반](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0013-a01/task.txt) | 274 · 38분 33초 | 입구 유지 | 복구 시도 소진 | 5 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0013-a01-cc296b0b744cfff2.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-13) |
| 12 · 오른쪽 | 12:33 · 435 | [양측 지지 후 바로 운반](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0012-a01/task.txt) | 87 · 9분 03초 | 집게 정렬 | 복구 시도 소진 | 0 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0012-a01-96ecd8d50be34bd9.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-12) |
| 11 · 왼쪽 | 12:39 · 435 | [양측 지지 후 바로 운반](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0011-a01/task.txt) | 217 · 27분 37초 | 입구 유지 | 복구 시도 소진 | 5 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0011-a01-58fbfe2672963426.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-11) |
| 10 · 오른쪽 | 12:22 · 240 | [입구 확인 후 운반](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0010-a01/task.txt) | 96 · 10분 28초 | 집게 정렬 | 복구 시도 소진 | 0 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0010-a01-396d1e71532a4d15.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-10) |
| 9 · 왼쪽 | 12:22 · 240 | [양측 지지 후 바로 운반](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0009-a01/task.txt) | 157 · 16분 54초 | 양측 지지 | 복구 시도 소진 | 0 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0009-a01-136d35bf160e5c10.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-9) |
| 8 · 오른쪽 | 11:16 · 240 | [당김 방향 시험](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0008-a01/task.txt) | 95 · 9분 45초 | 집게 정렬 | 영상에서 착의 단계 진전이 없어 종료 | 0 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0008-a01-02ea1141f90777e6.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-8) |
| 7 · 왼쪽 | 11:13 · 240 | [짧은 수직 상승](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0007-a01/task.txt) | 140 · 14분 39초 | 양측 지지 | 영상에서 착의 단계 진전이 없어 종료 | 0 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0007-a01-f63ee7df81a5154e.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-7) |
| 6 · 오른쪽 | 11:08 · 140 | [짧은 수직 상승](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0006-a01/task.txt) | 89 · 7분 49초 | 집게 정렬 | 영상에서 착의 단계 진전이 없어 종료 | 0 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0006-a01-bd184acd4e64d98f.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-6) |
| 5 · 왼쪽 | 11:05 · 140 | [당김 방향 시험](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0005-a01/task.txt) | 79 · 7분 55초 | 집게 정렬 | 영상에서 착의 단계 진전이 없어 종료 | 0 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0005-a01-5d95426e750f1180.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-5) |
| 4 · 오른쪽 | 10:58 · 43 | [당김 방향 시험](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0004-a01/task.txt) | 96 · 10분 12초 | 집게 정렬 | 같은 검증 동작 반복 실패 | 0 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0004-a01-e2f03b3a0161697f.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-4) |
| 3 · 왼쪽 | 10:58 · 43 | [짧은 수직 상승](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0003-a01/task.txt) | 78 · 7분 36초 | 집게 정렬 | 같은 검증 동작 반복 실패 | 0 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0003-a01-e7a17f01a35d648c.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-3) |
| 2 · 오른쪽 | 10:18 · 43 | [한 손목씩 입구 정렬](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0002-a01/task.txt) | 254 · 33분 28초 | 행동 보고 · 손 앞 운반 | 계획된 수집 중단 | 5 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0002-a01-4f6075e8a81bbced.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-2) |
| 1 · 왼쪽 | 10:18 · 43 | [지지하며 바깥 밑단 재파지](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/runs/atlas-demo0001-a01/task.txt) | 274 · 32분 54초 | 행동 보고 · 입구 유지 | 계획된 수집 중단 | 5 | [GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/media/atlas-demo0001-a01-ec5e56745a28ea00.gif) · [카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-1) |

‘이번 방법’ 링크는 해당 회차에 실제 전달한 초기 지시 원문(비공개 HF)입니다. ¹ 1·2는 당시 행동 모델의 보고입니다. 후속 회차의 집게 정렬은 준비 단계이며, 그 이후 파지·입구·손목은 기록된 독립 영상 판정으로 표시합니다. 마지막까지 유지했는지는 카드의 종료 관측에서 확인할 수 있습니다.
<!-- runs-end -->

## 같은 배치에서 비교한 결과

두 레인의 조건을 바꿔 네 초기 배치를 각각 두 번 실행했습니다. ‘첫 운반’에서는 두 집게가 실제 첫 움직임과 정착 뒤에도 옷을 지지하는지 봅니다. ‘손 앞’은 이어진 동작에서 입구와 양쪽 손의 위치를 별도로 확인한 단계입니다.

| 초기 배치 · 실제 시드 | 기준군 · 첫 운반 최대 20스텝 | 후보군 · 첫 운반 최대 5스텝 |
|---|---|---|
| 개발 · 240 | 15번 · 20스텝 유지 · 손 앞 177스텝 · 5점 | 16번 · 첫 운반 미도달 · 손 앞 미확인 · 0점 |
| 개발 · 435 | 18번 · 20스텝 유지 · 손 앞 265스텝 · 5점 | 17번 · 5스텝 유지 · 손 앞 미확인 · 5점 |
| 별도 검증 · 18207 | 19번 · 20스텝 이탈 · 손 앞 미확인 · 5점 | 20번 · 5스텝 불확실 · 손 앞 미확인 · 5점 |
| 별도 검증 · 22288 · 비교 미완료 | 22번 · 첫 운반 미도달 · 손 앞 미확인 · 0점 | 21번 · 5스텝 불확실 · 손 앞 199스텝 · 5점 · 운영자 종료 |

개발 시드 240과 별도 검증 시드 22288에서는 한쪽이 양측 파지를 확보하기 전에 마감됐습니다. **네 번째 쌍의 후보 21번은 운영자 종료로 정식 비교에서 제외했습니다. 5스텝 후보의 채택 판정은 보류됐고 첫 운반 최대 20스텝이 기준 계획으로 남았습니다.** 첫 운반 뒤 지지가 남았어도 손 앞까지 도달하지 못한 17번과, 첫 운반 검토에서 불확실했지만 이후 손 앞 도달을 확인한 21번을 따로 기록합니다. 24번은 기존 기준 계획을 적용한 독립 수집 회차입니다. [배정·원본 지표·채택 결정](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/campaign.json)

새 규칙을 적용한 회차의 시작부터 마감까지 중앙값은 28분 15초, 범위는 11분 55초–46분 55초입니다. 자율 제어 시작부터 **양측 지지를 유지해 손 앞에 도달하기까지**의 경과와 행동·독립 검토 호출 수는 15번 18분 43초(20+5), 18번 32분 21초(31+9), 21번 26분 08초(26+8)였습니다. 같은 시드에서 두 방법 모두 이 단계까지 도달한 쌍은 없었습니다. 수집이 쌓이면서 이 단계의 속도가 올라갔는지는 다음 비교에서 확인합니다.

## 재사용한 동작과 다음 시험

원본 동작·카메라 판정이 보존된 구간은 **22개**입니다. 초기 참조 4개와 새로 추가된 후보 18개입니다. 학습에 사용한 회차에서 카드 지정 26회 중 실제 집게 역할·동작이 일치한 경우는 18회였고, 그중 정착 뒤 유지 10회·이탈 2회·불확실 6회였습니다. 나머지 8회는 다른 동작으로 판정했습니다. 별도 검증 시드는 카드 선택·학습 집계에서 제외했습니다. [동작별 원본·재사용 이력](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/skills.json)

| 원본 동작 · 시드 | 다시 유지한 횟수 | 다른 시드에서 확인한 값 |
|---|---:|---|
| 7번 76→83 · 첫 파지 · 시드 240 | 3 | 435, 26385 |
| 7번 98→105 · 양측 파지 · 시드 240 | 5 | 435, 26385 |
| 11번 129→136 · 입구 유지 · 시드 435 | 1 | 동일 시드에서만 재현 |
| 14번 232→239 · 손 앞 운반 · 시드 531 | 1 | 240 |

Astra Ultra 분석기는 개발 시연 18번의 손 앞 도착(258→265)과 첫 손목 진입 실패(296→303)를 비교해 **노란 밑단을 두 손목에 먼저 함께 제시한 뒤 첫 소매에 진입하는 방법**을 후속 시험 후보로 제안했습니다. 이번 마감까지 해당 후보로 새 테이블 시연을 시작한 횟수는 0회입니다. 사용자가 영상을 리뷰하고 피드백한 뒤 시험 방향을 결정합니다. 이 후보로 재개하면 같은 시드에서 기존 한 손목 순차 진입과 추가 정렬을 비교합니다. 정착 후 양 손목에 밑단이 걸렸는지 양쪽을 각각 두 시점으로 확인하고, 실제 소매를 지난 손목과 공식 소매 점수를 별도로 확인합니다. [독립 분석의 실제 제안·인용 장면](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/analyst.json) · [18번 전체 영상](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-18)

### 손 앞 도착 뒤 막힌 지점과 다음 시연의 통과 기준

| 원본에서 관찰한 지점 | 다음 행동 | 통과 기준 |
|---|---|---|
| 15번은 손 앞 운반을 177스텝에 확인했으나, 189에서는 가까운 손끝이 입구 밖에 남았습니다. 245에서도 손끝에서 손목선까지의 구간이 가려졌습니다. | 지지한 접힘을 고정하고 가려진 쪽 손목 또는 머리 시점을 먼저 바꿉니다. 손끝이 밖이면 가장자리를 손끝 아래로 물리고 입구를 옆으로 벌립니다. | 같은 손의 손끝·손목·소매 테두리를 두 시점에서 추적할 수 있을 때 진입 시험을 시작합니다. |
| 18번은 265스텝에 손 앞까지 옮겼습니다. 296→303 정착 후에도 왼손끝과 손목이 노란 테두리 밖에 보였습니다. 21번도 199스텝에 손과 입구의 접촉·양측 지지를 확인했습니다. | 새 비교의 후보군은 같은 노란 밑단을 양 손목에 함께 제시한 뒤 한쪽 소매를 짧게 정렬합니다. 기준군은 기존의 한 손목 순차 진입을 유지합니다. | 후보 정렬은 양쪽 접힘과 같은 밑단이 정착 후 각 손목선에 남는지 손목마다 두 시점으로 검증합니다. 실제 소매 진입은 별도로 시험합니다. |
| 24번은 277스텝에 두 집게의 천은 남았지만, 입구가 두 손끝에 닿았는지 확인하기 어려웠습니다. | 겹쳐 보이는 쪽은 추가 전진 전에 반대 머리·손목 화면에서 로봇과 손끝 사이 경로를 드러냅니다. 시야가 확보되면 파지를 확인한 채 손끝을 향해 입구를 이동합니다. | 손 앞 도착은 양측 지지가 유지되고 식별 가능한 두 손이 실제 입구에 도달해야 합니다. 근거가 부족하면 관측을 바꾸거나 기존 복구 예산에서 다시 접근합니다. |

사용자 리뷰 후 새 출발 시연을 재개하면 **한쪽 손끝이 해당 소매 안에 있고 같은 테두리가 손목선을 지나 정착 후에도 유지되는 장면**을 서로 다른 두 시점에서 확인합니다. 첫 소매의 지지를 유지한 채 반대 소매를 따로 검증하고, 각각의 테두리를 팔꿈치 굽힘 너머로 옮깁니다. 영상상의 손목·팔꿈치 정착, 공식 첫 소매 점수, 목·어깨 점수는 따로 기록합니다. 새 비교에서 첫 소매 점수와 같은 단계까지의 시간·호출 수를 함께 확인한 뒤 이 접근을 채택할지 결정합니다. [15번 관측](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-15) · [18번 관측](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-18) · [21번 관측](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-21) · [24번 관측](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-24)

### 다음 수집의 스킬·하네스 점검

하네스에는 매 회차의 시작 시드, 고정한 프롬프트·카드, 실제 적용 동작과 스텝, 정착 영상, 독립 판정, 모델 호출 수·시간, 공식 항목별 점수가 연결됩니다. 다음 리뷰에서 원본 카드와 같은 동작이 다른 시드에서 다시 유지됐는지, 목표에 도달하기 전 어느 단계에서 기회가 사라졌는지 추적할 수 있습니다. 이번에는 다른 시드에서 파지와 운반을 재현했고, 첫 소매 득점과 양 팔꿈치 덮임 재현은 남았습니다. 행동 모델은 모든 회차에서 동일한 Astra ultra를 사용했습니다.

| 리뷰 판정 | 필요한 근거와 후속 조치 |
|---|---|
| 승격 검토 | 한 요소만 바꾼 후보와 기존 조건을 같은 실제 시드에서 비교합니다. 양쪽 모두 목표 단계의 시험을 실행하고, 후보에서 실제 동작·중립 정착 증거가 있어야 합니다. 개발 및 별도 검증에서 이전 단계의 유지와 공식 항목별 득점을 보존하고, 목표 정착·득점 또는 같은 목표까지의 시간·호출 수가 개선됐는지 확인합니다. 사용자 피드백을 받아 적용 범위를 결정합니다. |
| 보류 | 양측 파지에 이르지 못했거나, 손목이 가려졌거나, 운영자 종료로 기회가 없었던 경우를 각각 남깁니다. 동일 단계의 시간·호출 수를 양쪽에서 관측할 수 없으면 속도 개선도 보류합니다. 반복해서 시험 기회가 생기지 않으면 그 앞의 파지·입구 단계로 실험을 옮깁니다. |
| 퇴행 검사 | 현재 채택한 방법을 이전 기준과 새 초기 배치에서 다시 비교합니다. 어느 공식 점수 항목이 떨어지거나 같은 단계 유지·비용이 나빠지면 해당 분기와 실패 영상을 보존하고 이전 조건으로 복귀할 근거를 검토합니다. |

오늘은 새 수집 시작을 중단했습니다. 자동 배정·검증·카드 추가가 실제로 작동한 기록과, 검증을 마치지 못한 개선 후보를 함께 남깁니다. 다음 회차의 스킬·하네스 변경은 이 기록과 사용자 피드백을 바탕으로 결정합니다. [마감 원장과 복구 상태](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas/campaign.json)

**중간 상태 연습.** 15:45 KST 기준 복원 검사 28건 중 승인 4건, 판단 보류 20건, 접촉 손실 4건이었습니다. 다음 단계 실습 4건(총 105전이)에서 목표가 유지된 경로는 7번의 양측 파지→입구 벌리기 한 종류였습니다. 15번의 손 앞 상태로 시작한 별도 연습에서는 양쪽 지지와 노란 밑단을 유지했으나 왼쪽 손목선이 가리고 오른쪽 밑단은 손가락 아래에 남아 양 손목 제시는 불확실했습니다. 같은 상태의 실제 손목 진입 시험은 이탈로 마쳤습니다. 이 연습들은 위 새 출발 횟수와 공식 점수에서 제외했습니다. [입구 벌리기 GIF](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/resolve/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas-practice/atlas-demo0007-a01/two_supported_grasps-000105/stabilized/next-opening_lifted/practice.gif) · [양 손목 제시 GIF](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/resolve/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas-practice/atlas-demo0015-a01/carried_to_hands-000177/stabilized/next-bilateral_wrist_presentation/practice.gif) · [손목 진입 GIF](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/resolve/981a4dbbba554c744e412575a9678d2bbf627a08/output/atlas-practice/atlas-demo0015-a01/carried_to_hands-000177/stabilized/next-one_wrist/practice.gif)

## 공통 프롬프트와 회차별 변경점

행동 모델은 양쪽 모두 **GPT-6.2-Astra ultra**입니다. 새 테이블에서 공개 RGB-D 카메라 다섯 시점과 로봇 상태를 보고, 두 로봇이 각각 접근할 수 있는 노란 가장자리를 찾습니다. 한쪽이 지지를 유지하는 동안 반대쪽이 보이는 접힘을 잡습니다. 같은 접힘이 집게 이동을 따라오고 정착 뒤에도 남는지 확인합니다. 입구를 벌린 뒤 손끝·손목·팔꿈치를 각각 추적하며 옷을 이동합니다. 천이 빠지면 당김을 멈추고 장력을 풀어 재파지합니다. 가리면 관측 각도를 바꿉니다. 점수·시드·감독용 내부 물리 상태는 행동 모델의 관측에서 제외합니다. [공통 프롬프트 원문](../../participant/collection/prompts/atlas_fresh.txt) · [방법별 지시와 프롬프트 합성](../../participant/ops/dressing_atlas.py) · [회차별 실제 프롬프트가 보관된 비공개 데이터셋](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas)

| 적용한 회차 | 시작 조건과 비교 | 종료와 다음 회차 준비 |
|---|---|---|
| 1·2 | 가까운 테이블 2, 옷–마네킹 마찰 0.35, 같은 시드 43. 왼쪽은 반대쪽 지지 아래 바깥 밑단 재파지, 오른쪽은 한 손목씩 입구 정렬. | 사용자의 관측을 받은 뒤 행동 경계에서 계획 마감했습니다. 두 회차 모두 픽업 5점이었고 손목 통과 득점은 없었습니다. |
| 3–8 | 같은 배치에서 수직으로 짧게 드는 시험과 예정된 당김 방향의 시험을 비교했습니다. 시드 43, 140, 240에서 실시했습니다. | 동일 검증 반복 실패 또는 영상상 진전 정체로 마감했습니다. 7은 실제 상승 뒤 83스텝에서 첫 지지, 105스텝에서 양측 지지를 확인했습니다. 5·7에서 준비한 복구 행동이 기존 종료 규칙에 걸린 사례가 다음 변경의 근거입니다. |
| 9–14 | 9·10은 7과 같은 실제 시드 240에서 다시 시작했습니다. 양측 지지 뒤 바로 운반하거나, 입구를 먼저 확인하고 운반합니다. 후속 회차는 직전 레인의 관측과 검토 근거를 받습니다. | 불확실·이탈 뒤 정렬과 실제 복구 시험을 두 차례 보장하고, 부분 진전이 보이면 한 차례 더 허용했습니다. 11은 두 번째 시드에서 109스텝의 양측 지지와 136스텝의 입구 유지를 확인했습니다. |
| 15–18 | 개발 시드 240·435에서 첫 운반 최대 20·5스텝을 교차 배정했습니다. 네 참조 카드와 손목 판정 프롬프트는 두 레인에 공통으로 고정했습니다. | 한쪽 회차가 마감되면 그 레인에서 바로 다음 배치를 시작했습니다. 다른 레인이 같은 배치를 마치면 실제 시드·QC·공식 항목별 점수를 대조했습니다. |
| 19–22 | 개발에 쓰지 않은 실제 시드 18207·22288에서 기준과 후보의 좌우를 바꿔 재검증했습니다. | 공통 종료 조건은 목표 도달, 물리 시험 뒤 복구 한도, 320전이였습니다. 이 네 회차는 개발용 카드 집계에서 제외했고, 운영자가 마감한 21번을 포함한 마지막 비교는 미완료로 남겼습니다. |
| 24 | 시드 26385에서 현재 기준인 첫 운반 최대 20스텝으로 수집했습니다. | 사용자가 종료를 요청해 독립 수집을 마쳤습니다. 이 회차는 네 쌍의 방법 비교에서는 제외했습니다. |

리셋 때 실제 테이블과 마찰을 검증하고, 종료 후 행동 수와 센서·다음 관측의 연속성 및 로컬 점수를 확인합니다. 기술 QC, 득점, 학습 승인은 각각 기록합니다. 종료 시연은 번호 내림차순으로 자동 게시하며, 재시도는 같은 번호 안에서 시도 순서로 구분합니다. [공통 평가 기준](../competition/EVALUATION.md) · [시작·복구·마감 과정](atlas-rapid-review.ko.md)

## 점검에서 나온 세 가지 우선순위

1. **재사용할 동작을 구간 단위로 저장합니다.** 기술 QC를 통과한 전체 회차에서도 집게 닫기, 실제 상승 뒤 지지, 운반 뒤 지지는 구별해야 합니다. 9의 83스텝에서는 집게만 닫았는데 유지 판정이 났고, 첫 운반 뒤 R0 지지를 다시 확인할 수 없었습니다. 후보에는 시작 조건, 실제 행동, 두 시점의 정착 근거, 이탈 시 복구, 원본 시연·스텝을 연결합니다.
2. **같은 초기 조건에서 기존 방법과 후보를 비교합니다.** 비교에 쓴 시드, 실제 좌우 배정, 첫 운반에 도달한 회차 수와 운반 뒤 지지가 남은 횟수를 기록합니다. 선정에 쓰지 않은 배치에서 다시 확인하고, 같은 단계까지 실제 시간과 모델 호출 수도 함께 봅니다. 한 번의 높은 점수만으로 방법을 승격하지 않습니다.
3. **중간 상태 연습과 테이블 출발 평가를 분리합니다.** 어려운 상태는 그때 저장하고 복원·정착한 뒤 천과 집게의 위치 및 짧은 시험 동작을 원본과 비교합니다. 이 확인을 통과한 상태에서 다음 동작을 연습할 수 있습니다. 시연 25 재현과 최종 50점은 새 테이블 출발에서 평가하며, 최종 착의 성공에는 50점과 공식 `success=true`를 함께 봅니다. [설계 점검 전체](atlas-rapid-review.ko.md#atlas-learning-audit)

## 시연 14에서 이어갈 동작과 고칠 동작

14번은 **86스텝에서 첫 지지, 139에서 양측 지지, 170에서 입구 유지, 239에서 손 앞 운반**을 확인했습니다. 232→237스텝에 두 손끝과 노란 입구 사이의 틈이 닫혔고, 239에서 정착한 뒤에도 두 집게가 각각 입구를 받쳤습니다. 이후 첫 손목에서 세 차례 복구했지만 천과 집게가 손목선을 가렸습니다. 282스텝에 종료했고 평가 결과는 픽업 5/50입니다. 사용자가 영상에서 관찰한 실패는 **천이 손목 위로 지나간 것**입니다. 당시 독립 검토 기록은 손목 통과 ‘확인 불가’였습니다. 두 관측을 함께 보존합니다. [14번 고화질 영상과 회차 카드](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#demo-14)

| 손 앞에 도착한 뒤 보이는 상태 | 다음 동작 | 성공 또는 실패로 남길 근거 |
|---|---|---|
| 노란 밑단이 좁거나 손보다 위에 있음 | 양쪽 파지를 유지하고 밑단의 두 가장자리를 옆으로 벌립니다. 잘 보이는 한 손을 고르고 입구를 손끝 높이로 맞춥니다. | 손과 입구를 함께 볼 수 있는 두 시점, 손끝과 가장자리의 상대 위치를 기록합니다. |
| 한 손끝이 입구 안에 정렬됨 | 짧게 전진하고 정착시킵니다. 첫 손목이 들어가면 그쪽 지지와 소매 위치를 유지한 채 반대 손을 다른 소매 경로에 정렬합니다. | 손끝에서 전완까지 추적하여 소매 끝이 손목을 둘러싸는지 확인합니다. 반대쪽을 움직인 뒤에도 첫 손목이 유지되는지 다시 봅니다. |
| 밑단이 위로 지나감, 손끝이 바깥에 남음, 첫 손목이 빠짐, 또는 시야가 막힘 | 더 당기기 전에 남은 지지를 보존합니다. 위치가 빗나가면 실패한 쪽을 손끝 앞으로 되돌려 높이·폭을 다시 맞춥니다. 가려졌다면 먼저 관측 각도를 바꿉니다. | 마지막으로 확인한 지지·운반 구간과 실패한 손목 구간을 분리해 저장합니다. 실패한 시도에는 시작·정착 스텝, 어느 쪽인지, 카메라 판정과 다음 수정 동작을 남깁니다. |
| 서로 다른 소매에서 양 손목이 유지됨 | 한쪽씩 전완을 따라 팔꿈치까지 옮기며 반대쪽이 빠지지 않는지 확인합니다. | 양 손목과 양 팔꿈치를 다시 확인한 후 목·양 어깨로 진행합니다. 공식 소매 점수에는 손끝과 손목이 밖으로 나온 근거가 필요합니다. |

이 순서는 15번 이후 첫 비교의 좌우 공통 조건이었습니다. 같은 실제 시드에서 두 방법은 양측 지지 후 첫 운반 길이만 달리했습니다. 사용자 피드백은 이 비교를 시작하기 전에 반영했습니다. [공식 착의 평가 기준](../competition/EVALUATION.md)

### 두 손목에 먼저 걸치는 후속 가설

14:14 KST에 사용자가 15·18번의 영상을 보고 다른 순서를 제안했습니다. 한 손을 소매에 먼저 넣기 전에, 열린 노란 밑단을 양 손목에 함께 걸쳐 두 지점을 확보하면 이후 목선을 들고 어깨 너머로 옷을 옮기기 쉬울 수 있다는 가설입니다. 비교할 한 가지 변화는 **첫 소매 진입 전에 양 손목을 동시에 받치는 정렬을 추가하는 것**입니다. 관측에는 양측 접촉 유지, 각 손끝·손목의 실제 소매 통과, 목선 통과와 어깨 배점을 구별해 기록합니다. 당시 진행 중이던 첫 비교에서는 원래 배정을 유지했고, 두 손목 제시는 후속 비교 후보로 등록했습니다.

두 손목에 옷이 걸쳐진 자세만으로는 점수가 생기지 않습니다. 첫 손의 손끝과 손목이 실제 소매 밖으로 나오면 5점을 얻고, 그때 정해진 첫 팔의 반대 어깨를 옷이 지나면 추가 5점을 얻을 수 있습니다. 목 10점은 가슴이 옷 안에 있고 머리·목이 목선을 통과했는지를 따로 봅니다. 따라서 이 가설은 실제 점수 항목과 도달 시간으로 검증합니다. [첫 소매와 어깨의 처리 순서](../../src/PhyRC_Sim/Policy/evaluation.py#L207-L221) · [목 통과와 최종 성공](../competition/EVALUATION.md#score-items)

![주최 측 전·후면 영상 재생 시각 18.5–35.7초. 각 시각의 위쪽은 정면, 아래쪽은 후면이다. 열린 노란 밑단이 두 손 앞으로 이동해 머리를 지나고 끝에 얼굴이 드러난다.](atlas-official-route-1130.jpg)

주최 측 8배속 전·후면과 상공 영상을 다시 확인했습니다. 위 그림의 숫자는 MP4 재생 시각입니다. 18.5초에는 두 팔이 떨어져 앞으로 들려 있습니다. 21.5–25.5초에는 두 집게가 입구를 벌려 두 손 앞으로 가져오고, 후면에서 보면 두 전완 사이로 입구 안쪽이 보입니다. 27–31초에는 천이 머리와 양팔을 함께 가립니다. 33–35.7초에는 두 팔이 옷의 서로 다른 쪽으로 드러나고 얼굴이 나온 뒤 밑단이 몸통까지 내려옵니다. 이 영상은 양측을 먼저 정렬해 머리 쪽으로 넘기는 경로를 뒷받침합니다. 가려진 동안 두 손목에 천이 동시에 지지된 순간과 소매별 통과 순서는 특정할 수 없어 실제 시연에서는 별도로 검증합니다. [주최 측 전·후면 원본 8배속](https://raw.githubusercontent.com/rirolab/PhyRC_2027_Challenge/9afd513e926a82f1866a4b870135e33faba1358e/docs/videos/Front_Back_8x.mp4#t=18.5,35.8) · [주최 측 상공 원본](https://emprise.cs.cornell.edu/phyrc/assets/c27/media/teleop-overhead.mp4#t=18.5,35.8)

**첫 분리 연습 결과.** 15번의 177스텝 동작을 재생하고 20스텝을 추가 안정화해 새 197스텝 시작점을 검증했습니다. 이 상태에서 두 손목에 함께 걸치기를 네 차례 시험했습니다. 28전이 동안 두 집게의 천 지지와 이어진 노란 밑단을 유지했습니다. 마지막에 왼쪽 손목선은 접힘에 가렸고, 오른쪽 밑단은 손가락 아래에 남았습니다. 두 손목이 천을 함께 받친다는 근거가 부족해 정해 둔 연습 예산에서 종료했습니다. 목선 이동과 공식 득점은 이 연습에서 시험하지 않았습니다. 시작 화면을 포함해 29프레임, 20 Hz이며 전체 HDF5 검증을 통과했습니다. [5분할 원본 연습 GIF](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/resolve/4b4db345a4ef1e924a8de9c9123bcaf58d3b7fd3/output/atlas-practice/atlas-demo0015-a01/carried_to_hands-000177/stabilized/next-bilateral_wrist_presentation/practice.gif) · [관측 판정과 실제 행동](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/tree/4b4db345a4ef1e924a8de9c9123bcaf58d3b7fd3/output/atlas-practice/atlas-demo0015-a01/carried_to_hands-000177/stabilized/next-bilateral_wrist_presentation)

## 운영자 피드백 사이에 무엇을 스스로 개선하는가

| 시점 | 시스템이 내리는 결정 | 나중에 확인할 기록 |
|---|---|---|
| 한 동작이 끝날 때 | 첫 파지, 두 번째 파지, 입구 벌리기, 손 앞 운반, 첫 소매, 반대 소매로 나누어 검사합니다. 집게가 실제로 움직였는지와 천이 정착 뒤에도 따라왔는지를 확인합니다. | 원본 회차와 행동 전·직후·정착 스텝, 실제 집게 이동량, 카메라별 근거, 성공·이탈·불확실 판정. |
| 한 회차가 끝날 때 | 검증을 통과한 동작을 보관합니다. 이후 회차에 같은 카드가 전달됐더라도 실제 사용 및 성공을 따로 셉니다. | 제공한 카드, 실제 사용, 유지 횟수, 원본과 다른 시드에서 재현한 횟수, 다음 단계에서 발생한 실패. |
| 같은 초기 조건의 개발 비교가 모일 때 | 별도 Astra 분석기가 완료한 개발 시연의 영상과 항목별 점수를 보고 유지할 동작과 실패한 구간을 한 쌍으로 인용합니다. 다음 시험에는 시야 변경, 밑단 높이, 입구 폭, 반대 소매 진입 때의 첫 팔 지지 중 한 요소만 바꿉니다. | 근거 시연·스텝, 원인 가설, 바꿀 동작, 예상되는 판정과 비용. 모델 제안을 사용할 수 없으면 측정한 실패 빈도로 정한 대안을 출처와 함께 기록합니다. |
| 새 방법을 채택할 때 | 기준군과 후보군의 레인을 바꿔 같은 실제 시드에서 비교합니다. 같은 착의 단계까지 걸린 시간·호출 수, 지지 유지 여부, 부분점수를 확인하고 선정에 쓰지 않은 시드에서 재검증합니다. | 채택·유지·회귀 결정 및 근거. 기회 자체가 적거나 재현되지 않은 시험도 보존하고, 이후 비교에서는 앞서 막힌 단계를 다시 선택할 수 있습니다. |

시연 횟수와 카드 수는 개선 여부를 판단하는 분모입니다. 5점이 처음 생긴 시각, 실제 첫 소매 통과 점수, 손목 단계까지 걸린 시간과 다른 시드에서의 재현 횟수가 함께 올라가는지 봅니다. 현재 개선 대상은 고정된 Astra 행동 모델에 제공하는 동작·복구 지시와 실험 배정입니다. [동작 기록과 재사용](../../participant/collection/atlas_skills.py) · [단계별 비교와 채택](../../participant/ops/atlas_recipes.py) · [자동 분석](../../participant/collection/atlas_analyst.py)

## 자동 수집 관측 기록

<!-- window-start -->
**13:24:37 KST에 오른쪽 16번부터 관측을 시작했습니다. 전체 마감과 중간 점검 시점은 사용자가 피드백할 때 정하기로 했습니다.** 14:40 KST에 최초 예약을 해제하고 같은 캠페인·시연 번호·비교 조건으로 계속 수집하도록 변경했습니다. 13번은 원래 조건으로 마감했고 왼쪽 15번이 시드 240 기준군으로 합류했습니다. 개별 시연은 자체 목표·복구 예산·전이 한도에 따라 종료하고 다음 시연으로 이어집니다. 최근 마감 결과와 원본 GIF는 표 갱신 사이에도 갤러리에 자동 반영됩니다. [실시간 관제실](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/) · [종료 시연 갤러리](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/)

첫 비교에 제공한 동작 카드는 4개입니다. 7번 76→83의 첫 지지, 7번 98→105의 양측 지지, 11번 129→136의 입구 유지, 14번 232→239의 손 앞 운반입니다. 기준군은 첫 운반을 최대 20스텝, 후보군은 최대 5스텝으로 제한합니다. 각 회차에서 카드가 제공됐는지, 실제 동작이 카드와 맞았는지, 다른 초기 상태에서도 정착 뒤 유지됐는지를 각각 집계합니다.

중간 연습의 첫 검사는 7번 105스텝에서 실시했습니다. 독립 검토기는 복원 뒤 네 카메라에서 두 접힘의 지지를 확인했습니다. 다만 정착할 때 R0 집게 위치가 원래보다 52.2 mm 달라 허용 오차 20 mm를 넘었습니다. 당시 리프트 속도가 남아 있었습니다. 같은 동작을 재생한 뒤 연습 환경에서만 중립 동작 25스텝을 더 진행하고 130스텝에 별도 상태를 저장했습니다. 재복원 오차가 R0 3.20 mm, R1 2.97 mm로 줄었고, 세 카메라에서 짧은 리프트와 이완 뒤에도 같은 두 접힘이 유지됐습니다. **7번 130스텝은 양측 파지 이후 연습용으로 승인**, 7번 105스텝과 11번 136스텝의 원래 복원 상태는 보류했습니다. 각각 독립 기록을 남기고 새 출발 횟수나 점수에서는 제외합니다.
**13:42 KST · 실제 재사용 시험.** 검증한 7/130 상태에서 새 연습 환경을 열었습니다. Astra가 두 집게를 5스텝 들어 올리고 2스텝 안정화하자 두 머리 카메라와 R0 손목 카메라에서 입구의 두 가장자리와 양측 지지가 유지됐습니다. 행동 결정 1회, 실제 7전이, 시작 화면을 포함한 8프레임과 HDF5 전수 검증 결과를 보존했습니다. 이 결과는 중간 상태에서 다음 단계로 진행할 수 있었던 사례입니다. 같은 시각 새 테이블 출발 16번은 첫 파지 시험 3회가 불확실 1회·이탈 2회로 끝났고 0/50이었습니다. [5분할 원본 연습 GIF](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/resolve/fcb2b558fb582ba0d82d494e6724547176144d0f/output/atlas-practice/atlas-demo0007-a01/two_supported_grasps-000105/stabilized/next-opening_lifted/practice.gif) · [7/130에서 입구 벌리기 연습 기록](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/ca5b369978540137c83304369f8c77ef68e8e6a1/output/atlas-practice/atlas-demo0007-a01/two_supported_grasps-000105/stabilized/next-opening_lifted/report.json) · [실제 동작과 근거 영상 프레임](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/tree/ca5b369978540137c83304369f8c77ef68e8e6a1/output/atlas-practice/atlas-demo0007-a01/two_supported_grasps-000105/stabilized/next-opening_lifted)

**14:07 KST · 손목 영상 재검토.** 15번은 170스텝의 손끝 앞 틈이 177에 닫혔고, 182–187에 R0 손목 화면에서 노란 밑단이 손을 따라 휘었습니다. 18번은 229–253에 단과 전완이 한 시점에서 겹쳤으나 머리 화면에 옆 틈이 남고 반대 손끝이 가렸습니다. 이 시각 두 회차 모두 픽업 5점, 첫 소매·두 번째 소매 각 0점이었고 독립 손목 통과는 0회였습니다. [15번 177–189스텝 검토 영상](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/resolve/981a4dbbba554c744e412575a9678d2bbf627a08/output/segment-review/media/atlas-demo0015-a01/hold-0011.mp4) · [18번 246–253스텝 검토 영상](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/resolve/981a4dbbba554c744e412575a9678d2bbf627a08/output/segment-review/media/atlas-demo0018-a01/hold-0014.mp4)

15번에서 182→187의 동작 뒤 189까지 정착시키자, 두 시점에서 가까운 오른손끝이 입구 밖에 남고 노란 가장자리가 주먹 아래를 지났습니다. 먼 왼손은 가려졌습니다. 이 첫 시도는 손목 진입 실패로 기록하고 남은 지지를 유지하며 정렬을 다시 시작했습니다. [15번 177–189스텝 원본](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/resolve/981a4dbbba554c744e412575a9678d2bbf627a08/output/segment-review/media/atlas-demo0015-a01/hold-0011.mp4)

**14:24 KST · 첫 1시간.** 새 조건에서 종료·QC를 마친 15·16·18번은 5·0·5점입니다. 기존 카드 사용 표기 14회 중 집게 역할과 이동 방향이 실제로 일치한 8회에서 유지 4회·이탈 2회·불확실 2회를 기록했습니다. 7번에서 얻은 첫 파지 및 양측 파지가 시드 435에서, 14번의 손 앞 운반이 시드 240에서 다시 유지됐습니다. 보관 구간은 13개(초기 4 + 새로 검증한 9)이며, 같은 종류의 동작을 다른 회차·집게 역할·스텝에서 검증한 구간도 포함합니다. 첫 소매·목·어깨 점수는 아직 0입니다.
<!-- window-end -->
