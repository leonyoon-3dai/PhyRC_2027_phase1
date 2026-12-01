# 관제실

12월 1일 11:25 KST에 좌우 시연을 재개했습니다. 21번과 24번은 새 테이블에서 시도 2로 출발했습니다. [12/1 실험 내용 정리](20261201-atlas-review.ko.md) · [실시간 관제실](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/)

[![11/30 실험 내용 정리](../assets/atlas-1130-review.svg)](20261130-atlas-review.ko.md)

**11월 30일 15:48 KST에 자동 수집을 마감했습니다.** 23개 시연을 검증했고 최고 점수는 픽업 5/50입니다. 왼쪽 21번과 오른쪽 24번은 운영자 요청으로 종료했습니다.

| 하려는 일 | 열기 |
| --- | --- |
| GPU 서버가 꺼진 뒤 시연 다시 보기 | [종료 시연 갤러리](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/) · 소유자 ChatGPT 계정으로 열고 카드를 누르면 0스텝부터 끝까지 5분할 GIF가 재생됩니다. |
| 인터넷 없이 전체 영상 보기 | [11/30 오프라인 갤러리 ZIP](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/resolve/gallery-2026-11-30/exports/2026-11-30/atlas-offline-gallery.zip?download=true) · 인터넷이 연결돼 있을 때 권한이 있는 Hugging Face 계정으로 받습니다. 전체 압축을 풀고 `index.html`에서 시연을 선택하세요. 475 MiB, 23개 시연, 4,193프레임입니다. |
| 손목 접근 이후 막힌 장면과 다음 후보 리뷰 | [실험 결과 · 스킬 재사용 · 다음 시험](20261130-atlas-review.ko.md#재사용한-동작과-다음-시험) · 정착 영상, 소매 항목 점수, 다른 시드에서의 재현 여부를 함께 봅니다. |
| 클린 서버에서 이어가기 | [클린 서버 복원과 재개](atlas-server.ko.md) · 새 Brev 서버의 Codex에 저장소 주소를 전달하면 최신 코드와 비공개 HF 마감 원장을 준비합니다. 새 수집은 리뷰 뒤 재개 요청 시 시작합니다. |
| 수집 중 좌우 영상과 성능 보기 | [실시간 관제실](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/) · [휴대폰 접속 안내](#휴대폰-접속-안내) · [한국어 수집 계획](atlas-rapid-review.ko.md) |

## 세 그룹의 시연 찾기

| 그룹 | 화면 번호와 시작점 | 기록 |
| --- | --- | --- |
| G1 · Pilot | 이전 1–45의 원래 번호와 분기 계보. 33·34는 계획만 남아 있고 39는 163전이까지 보존됐다. | [Pilot 영상과 원본 계보](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/#videos) |
| G2 · Atlas 초기 수집 | 왼쪽 23번까지, 오른쪽 26번까지 실제 기록된 새 테이블 시연. 같은 번호의 재시도는 원본 실행 ID의 `a01`, `a02`로 구분한다. | [G2 갤러리](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/?group=G2) · [11/30 검증 기록](20261130-atlas-review.ko.md) · [12/1 회차 기록](20261201-atlas-review.ko.md#회차별-관측) |
| G3 · 새 출발 F와 이어하기 C | 왼쪽 25번 `G3-F001`, 27번 `G3-F002`는 각각 새 테이블에서 출발한다. 오른쪽 28번 `G3-C001`, 30번 `G3-C002`는 검증된 가장 앞선 자세에서 출발한다. 손 앞 운반까지 재현되면 왼손 소매 진입을, 왼손목 정착이 재현되면 오른손 소매 진입을 연습한다. 오른손 진입이 실패하면 확인된 자세에서 방법을 바꾸고, 양 손목이 검증되면 다음 관절로 진행한다. | [G3 새 출발](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/?group=G3-F) · [G3 이어하기](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/?group=G3-C) · [12/1 시작점·모델·종료 결과](20261201-atlas-review.ko.md#회차별-관측) |

번호는 배정을 나타낸다. 실제 시작 시각과 시도별 원본 ID는 실험 기록에서 확인한다. C의 부모 회차·단계·저장 스텝은 시작 자세의 출처이며, 복원 뒤 새로 실행한 전이는 0부터 센다.

## 휴대폰 접속 안내

휴대폰 브라우저에서 실시간 관제실을 열고 소유자의 ChatGPT 계정으로 로그인합니다. 관제실은 본인만 열람할 수 있습니다. Brev 인스턴스를 **Running**으로 두면 노트북을 덮거나 Jupyter 탭을 닫아도 양쪽 시연과 HF 백업이 계속됩니다.

| 보고 싶은 내용 | 화면에서 확인할 곳 |
| --- | --- |
| 지금 양쪽에서 무엇을 하는지 | 양쪽 5분할 영상은 각 시연의 0스텝부터 반복 재생됩니다. 새 스텝은 다음 반복에 포함됩니다. **최신 관측 보기**를 누르면 마지막 5분할 정지 화면을 볼 수 있습니다. |
| 천이 집게를 따라왔는지, 손목을 실제로 통과했는지 | **회차 상세**에서 최근 관측과 종료 조건을 확인합니다. 전이 수는 실행한 동작의 길이이며, 파지 유지나 소매 통과는 카메라 증거로 판정합니다. |
| 얼마나 기다렸는지 | **실행 성능**에서 모델 응답과 시뮬레이터 명령 처리 시간을 확인합니다. **전이/분**은 최근 최대 5분의 처리량이며 처음 30초는 측정 대기입니다. |
| 서버에 얼마나 여유가 있는지 | **실행 성능**을 열어 두면 CPU 사용률과 I/O 대기, 사용 가능한 RAM, GPU 사용률과 VRAM, 저장 공간이 자동 갱신됩니다. 성능 기록은 30초마다 보관합니다. |
| 회차가 바뀐 이유 | **종료 시연 갤러리**를 열어 두면 종료된 시연이 번호 내림차순으로 자동 추가됩니다. 시작·종료 조건과 실행 시간을 확인하고 검증된 5분할 영상이 준비되면 같은 카드에서 재생합니다. **수집 이력**에서도 종료 사유를 확인합니다. |

랩탑으로 돌아오면 기존 Brev 인스턴스의 Jupyter를 다시 열면 됩니다. GPU 서버가 중단되면 생방송과 서버 원본 MP4 재생이 중단됩니다. 갤러리에 보관된 GIF와 종료 기록은 계속 볼 수 있습니다. 클린 서버로 옮길 때는 비공개 HF 백업을 복원한 다음 새 영상 터널을 기존 관제실 주소에 연결합니다. [서버 복원](atlas-server.ko.md) · [영상 연결](atlas-observatory.ko.md) · [기준 시연 25](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/?demo=25#videos)
