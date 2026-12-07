# 2026년 12월 7일 Episode Studio 마감

[수집기 운영과 클린 서버 재개](../active/episode-studio.ko.md#호스트-실행과-파일럿) · [비공개 Episode Studio](https://phyrc-episode-studio.jovial-hero-3705.chatgpt.site)

마찰 0.5 환경에서 운영자가 수집한 에피소드 3건, 총 **4,693전이**를 마감했습니다. 각 로컬 매니페스트를 고정 HF 리비전에서 다시 읽어 바이트 단위로 대조하고, 원본 묶음의 원격 크기와 SHA‑256을 로컬 업로드 영수증과 확인했습니다. 마감 시 처리 중인 명령은 0건입니다.

| 마감 KST | 조작 | 전이 | 원본 묶음 | 비공개 HF 원본 |
| --- | --- | ---: | ---: | --- |
| 12:17:31 | 채팅 지시 | 272 | 0.75 GB | [고정 리비전 `d08eae0`](https://huggingface.co/datasets/leonayoon/phyrc-interactive-episodes-v1/tree/d08eae0d60c52aa88ec2071cace70550b069a5c8/episodes/episode-cd766e478a6a49c7b004f745cb10ecfd) |
| 13:30:22 | 버튼 직접 조작 | 757 | 1.96 GB | [고정 리비전 `4d3bc27`](https://huggingface.co/datasets/leonayoon/phyrc-interactive-episodes-v1/tree/4d3bc270477b267a0a68e8f4c46ae89bcdf58f7a/episodes/episode-1ce27285791a4cc4a14388a46fa55eb1) |
| 16:23:01 | 버튼 직접 조작 · 손목 도식 | 3,664 | 10.71 GB | [고정 리비전 `e852066`](https://huggingface.co/datasets/leonayoon/phyrc-interactive-episodes-v1/tree/e852066bc8e5b00bc89c6917ce536decd8408602/episodes/episode-ab07653b5b254bb3b16615423122fb7b) |

마지막 에피소드는 로컬 저장 완료부터 `HF 백업 완료`까지 **1분 26초** 걸렸습니다. 세 원본 묶음의 합계는 13.43 GB입니다.

## 다음 클린 서버

- 12월 7일 배포 소스에는 로봇별 방향·수치 조작, 북쪽 기준 지도와 손목 요·피치·롤 도식이 들어 있습니다. [실행 소스 커밋 `7f09912`](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/commit/7f099122a6c621f34d92abc78ac366a71a3871c4)
- 기존 Site 프로젝트 ID는 `appgprj_6b1608de231c81918ade6904ac9e3a6a`입니다. 마감 당시 저장 버전 5의 ID는 `appgprj_6b1608de231c81918ade6904ac9e3a6a~appgver_2135e06994c08191a26bb97f6697d3ba`입니다. 새 터널 주소와 새 호스트 키를 Site 환경에 연결하고 같은 비공개 버전을 다시 배포할 수 있습니다. [재연결 순서](../active/episode-studio.ko.md#호스트-실행과-파일럿)
- 첫 에피소드 전이 0까지 예상 시간은 Isaac Sim 이미지와 런타임 캐시가 준비된 GPU 호스트에서 **5–10분**, 이미지 다운로드와 빌드부터 시작하는 호스트에서 **15–40분**입니다. 오늘 첫 에피소드의 시뮬레이터 초기화는 2분 48초였습니다. 새 호스트의 네트워크와 인증 준비 상태에 따라 달라집니다.

마감 점검에서 이 호스트의 별도 경로에 GitHub 저장소를 새로 복제했습니다. 기존 Docker 이미지를 사용해 런타임 자산을 새로 생성하고, 공식 체크포인트 3의 물리 소스와 테스트 33개를 확인했습니다. 웹 번들은 배포본과 바이트 단위로 일치했습니다. 이 점검은 26초였으며, 첫 에피소드 초기화 시간은 위 예상에 따로 포함했습니다.
