# 2026년 12월 8일 Episode Studio 마감

[수집기 운영과 클린 서버 재개](../active/episode-studio.ko.md#호스트-실행과-파일럿) · [비공개 Episode Studio](https://phyrc-episode-studio.jovial-hero-3705.chatgpt.site)

공식 체크포인트 3의 마찰 0.5 환경에서 버튼으로 직접 조작한 에피소드 1건, 총 **14,454전이**를 저장했습니다. 운영자가 종료했고 캡처는 `complete`로 기록됐습니다. 마감 시 열린 에피소드와 처리 중인 명령은 0건입니다.

| 시작 요청 KST | 전이 0 준비 KST | 로컬 저장 완료 KST | 전이 | 로컬 원본 |
| --- | --- | --- | ---: | ---: |
| 08:44:52 | 08:47:41 | 22:35:16 | 14,454 | 42.20 GB |

이동 2,877건과 시작·저장 2건을 직접 조작으로 처리했습니다. 실행 중 셔츠–마네킹 마찰과 천–천 마찰이 모두 0.5로 확인됐습니다. [실행 소스 커밋 `602bbf5`](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/commit/602bbf5cd57740f12e25deefc094946bd20015ff)

## 비공개 백업

22:40:26 KST에 **42.20 GB** 원본 묶음의 비공개 백업을 검증했습니다. 로컬 저장부터 5분 10초가 걸렸습니다. 고정 리비전에서 에피소드 매니페스트를 다시 받아 로컬과 바이트 단위로 대조하고, 원격 원본 묶음의 크기와 SHA-256을 업로드 영수증과 일치시켰습니다. [비공개 HF 고정 리비전 `a03c3aa`](https://huggingface.co/datasets/leonayoon/phyrc-interactive-episodes-v1/tree/a03c3aaaee2305ddd13b1cfc7cbce8b603e086ca/episodes/episode-95a3286405c34811a04d066cf56da3b0)

## 다음 수집

12월 9일에는 기존 Episode Studio에서 **수집 시작**을 눌러 전이 0의 새 에피소드를 엽니다. 서버를 교체할 때는 아래 연결 절차를 따릅니다.

GitHub `main`에서 수집기를 준비하고, 작업 계정에서 브라우저로 Hugging Face 인증을 마친 뒤 비공개 데이터셋 쓰기 권한을 확인합니다. 기존 Site를 새 호스트에 연결하고 수집기 상태를 확인합니다. [브라우저 인증](../active/episode-studio.ko.md#hugging-face-브라우저-인증) · [서비스 실행과 Site 재연결](../active/episode-studio.ko.md#서비스-실행)
