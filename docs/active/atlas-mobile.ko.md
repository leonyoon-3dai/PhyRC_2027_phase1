# 관제실

[현재 수집](#episode-studio) · [Atlas 관측과 영상](#atlas-views) · [그룹별 시연 찾기](#그룹별-시연-찾기) · [휴대폰 접속](#휴대폰-접속-안내) · [Atlas 복원](#atlas-restore)

## Episode Studio

현재 수집은 공식 체크포인트 3의 마찰 0.5에서 전이 0부터 시작합니다. 운영자는 다섯 카메라와 두 로봇의 상태를 보고 방향 버튼과 숫자 입력으로 조작합니다. 저장한 에피소드의 원본은 별도 비공개 데이터셋에 보관합니다. [비공개 Episode Studio](https://phyrc-episode-studio.jovial-hero-3705.chatgpt.site) · [화면 운용과 원본 열람](episode-studio.ko.md)

<a id="atlas-views"></a>

## Atlas 관측과 종료 갤러리

마찰 0.35의 Atlas 수집은 12월 7일 마감해 보관했습니다. 갤러리의 다섯 카메라 GIF와 종료 기록은 GPU 서버가 꺼져 있어도 소유자 계정으로 열 수 있습니다. 실시간 관제와 서버 원본 MP4는 Atlas 서버와 영상 터널을 연결한 환경에서 사용합니다. [12월 7일 결과와 최종 백업](../archive/atlas-collection-history.ko.md#2026년-12월-7일-복원-후-시연)

| 하려는 일 | 화면과 자료 |
| --- | --- |
| 종료 시연 재생 | 실행 카드를 열어 종료 사유와 실행 시간을 확인하고, **전체 전이 GIF 재생**으로 최초 관측부터 마지막 전이까지 봅니다. [종료 갤러리](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/) |
| 오프라인에서 보기 | 권한이 있는 HF 계정으로 ZIP을 받아 전체 압축을 푼 뒤 `index.html`에서 선택합니다. 11월 30일 묶음은 475 MiB, 23개 시연, 4,193프레임입니다. [오프라인 갤러리 ZIP](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/resolve/gallery-2026-11-30/exports/2026-11-30/atlas-offline-gallery.zip?download=true) |
| 서버 연결 후 좌우 관측 | 좌우 레인별 실행 ID·전이와 상태를 확인합니다. **최신 관측 보기**는 마지막 5분할 정지 화면을 엽니다. [Atlas 실시간 관제실](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/) · [관제실 운영](atlas-observatory.ko.md) |
| 손목 접근과 복구 검토 | 정착 영상, 소매 항목 점수, 다른 시드에서 같은 동작의 재현 여부를 확인합니다. [11월 30일 결과와 다음 시험](20261130-atlas-review.ko.md#재사용한-동작과-다음-시험) · [파지·손목 판독 기준](atlas-rapid-review.ko.md) |

### 프레임 관측과 피드백

1. 종료 갤러리의 **프레임 열기 · 관측**에서 원하는 전이를 선택합니다. 서버가 연결된 라이브 카드에서는 **이 장면 관측**을 누르면 화면에 나오던 실행 ID, 원본·재생·신규 전이, 다섯 카메라 사진이 고정됩니다.
2. 관측한 손을 지정하고 화면에서 보이는 접힘, 손끝, 소매 테두리 등을 기록합니다. 저장 확인 번호는 고정한 사진의 SHA-256과 연결됩니다. 정착 뒤에도 같은 관계가 보이는지 확인합니다.
3. 팔꿈치 방향 시험의 **당김 구간**은 실제 당김과 바로 뒤 중립 정착을 합한 전이입니다. 70전이 최소 기준을 적용한 회차는 화면에 기준도 표시합니다. 같은 팔에서 손목부터 센 흰 줄과 노란 밑단의 간격이 정착 뒤에도 좁게 남는지 확인합니다. [12월 1일 관측과 당김 기록](20261201-atlas-review.ko.md)

47·48번에서는 당김 횟수와 모델 판단 수를 통계로 기록했습니다. 다음 동작이 거절되면 자세를 유지한 상태에서 새 동작을 계획했고, 같은 밑단이 팔꿈치 쪽으로 이동할 때 당김을 계속했습니다. 정체나 위험은 해당 전이의 관측으로 남겼습니다. [47·48번 재개와 후속 출발점](20261201-atlas-review.ko.md#4748번-재개와-4950번-출발점-승계-기준)

<a id="세-그룹의-시연-찾기"></a>

## 그룹별 시연 찾기

| 그룹 | 번호와 출발 계보 | 영상과 기록 |
| --- | --- | --- |
| G1 · Pilot | 1–45의 원래 번호와 분기 계보입니다. 33·34는 계획이며 39는 163전이까지 보존했습니다. | [Pilot 전체 영상](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/#videos) · [시연과 계보](../gallery/pilot45/README.ko.md) |
| G2 · 초기 Atlas | G3 이전 회차입니다. 25번은 새 테이블에서, 28·30번은 기존 손 앞 자세에서 출발했습니다. | [G2 갤러리](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/?group=G2) · [11월 30일 결과](20261130-atlas-review.ko.md) · [12월 1일 회차 기록](20261201-atlas-review.ko.md#회차별-관측) |
| G3 · 좌우 비교 | 33–70번입니다. 첫 라운드의 왼쪽 33번은 Atlas 26의 동작을 239전이까지 재생했고, 오른쪽 34번은 같은 원본의 203전이 물리 슬롯을 복원했습니다. | [왼쪽 시연](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/?group=G3-L) · [오른쪽 시연](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/?group=G3-R) · [26번 원본](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/#atlas-demo0026-a01) |
| G4 · 상체 착의 | 71–78번에서 한 로봇씩 재파지하고 어깨를 볼 수 있도록 위치를 바꿨습니다. | [G4 갤러리](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/?group=G4) · [12월 2일 그룹별 기록](20261202-atlas-review.ko.md#오늘-바뀐-전략과-결과) |
| G5 · 목둘레 유도 | 79번부터 R0의 목둘레 유도와 R1의 시야 조정을 시험했습니다. 후속 회차는 레인과 시도별로 찾을 수 있습니다. | [G5 갤러리](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/?group=G5) · [출발 계보와 후속 기록](../archive/atlas-collection-history.ko.md#시연-그룹과-출발-계보) |

G3에서는 양쪽이 검증된 진전을 얻으면 각자 이어갔고, 한쪽만 진전하면 양쪽이 그 종료 자세를 사용했습니다. 두 레인 모두 진전이 없으면 각자의 출발 자세로 돌아갔습니다. 원본 재생 구간과 신규 전이를 구분하고 재시도는 전체 실행 ID로 찾습니다. 49번은 47번의 62전이, 50번은 48번의 74전이 물리 슬롯을 사용했으며 복원 첫 화면에서 양쪽 지지를 확인하는 절차를 적용했습니다. [G3 비교와 출발점 승계](20261201-atlas-review.ko.md#4748번-재개와-4950번-출발점-승계-기준)

종료 시연 상세에는 종료 슬롯의 전이와 SHA-256이 표시됩니다. G3의 **후속 출발점**은 별도 복원·접촉 검증을 거쳐 등록한 슬롯입니다. **미저장 확인**은 슬롯 점검 결과이고 **저장 기록 미확인**은 확인할 근거가 없는 이전 회차에 표시됩니다.

## 휴대폰 접속 안내

휴대폰 브라우저의 비공개 화면은 소유자의 ChatGPT 계정으로 엽니다. Atlas를 재현하는 호스트에서 Brev 인스턴스를 **Running**으로 유지하면 노트북이나 Jupyter를 닫아도 호스트에 설치된 수집·백업 서비스가 동작을 이어갑니다. [Episode Studio](https://phyrc-episode-studio.jovial-hero-3705.chatgpt.site) · [Atlas 관측](#atlas-views)

| 보고 싶은 내용 | 화면에서 확인할 곳 |
| --- | --- |
| 화면에서 파지 유지나 손목 통과 확인 | **회차 상세**에서 최근 관측과 종료 조건을 보고 다섯 카메라를 대조합니다. 전이 수는 실행한 동작의 길이입니다. |
| 모델과 시뮬레이터 대기 | **실행 성능**에서 모델 응답·명령 처리 시간을 확인합니다. 전이/분은 최근 최대 5분의 처리량이며 처음 30초는 측정 대기입니다. |
| 서버 자원과 종료 사유 | **실행 성능**은 CPU·I/O 대기·RAM·GPU·VRAM·저장 공간을 표시하고 30초마다 성능을 기록합니다. 종료 사유는 **수집 이력**과 갤러리에서 확인합니다. |

<a id="atlas-restore"></a>

## Atlas 클린 서버 복원

원본 HDF5와 종료 슬롯을 열람하려면 비공개 Hugging Face 접근 권한이 필요합니다. 재현할 날짜의 고정 리비전을 선택해 새 호스트에서 데이터와 증거를 복원하고 검증합니다. 라이브 관측이 필요하면 복원 후 새 HTTPS 터널을 기존 비공개 Site에 연결합니다. 실행 재개는 검증과 운영자 승인 뒤에 진행하는 절차입니다. [회차별 HF 원본 찾기](../archive/atlas-collection-history.ko.md#atlas-raw-data) · [복원과 검증 안내](atlas-server.ko.md) · [관제실 HTTPS 연결](atlas-observatory.ko.md#클린-서버와-https-연결)

| 기준 시점 | 보관 기록 |
| --- | --- |
| 12월 7일 최종 보관 | 종료 원장 350건과 캡처 QC 통과 292건의 검증 결과, 복원 후 좌우 시연과 실제 종료 사유입니다. [최종 리비전과 확인 기록](../archive/atlas-collection-history.ko.md#2026년-12월-7일-복원-후-시연) |
| 12월 5일 당시 인계 | 좌측 295번의 52전이와 우측 304번의 102전이를 복원하는 고정 시점입니다. [12월 5일 복원 기록](atlas-recovery-20261205.md) |
| 12월 4일 당시 인계 | 좌측 263번과 우측 266번의 마감, 265·268번의 당시 재현 계획을 보존한 시점입니다. [12월 4일 마감](20261204-atlas-review.ko.md) · [12월 4일 복원 기록](atlas-recovery-20261204.md) |

[날짜별 Atlas·Pilot 기록](../ARCHIVE.md#chronology) · [기준 시연 25](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/?demo=25#videos)
