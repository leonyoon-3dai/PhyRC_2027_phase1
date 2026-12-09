# 2026년 12월 9일 Episode Studio 마감

[수집기 운영과 클린 서버 재개](../active/episode-studio.ko.md#호스트-실행과-파일럿) · [비공개 Episode Studio](https://phyrc-episode-studio.jovial-hero-3705.chatgpt.site)

공식 체크포인트 3에서 독립 에피소드 2건, 총 **8,486전이**를 저장했습니다. 두 에피소드는 전이 0에서 시작했고 셔츠–마네킹과 천–천 마찰은 모두 0.5였습니다. 운영자가 두 실행을 종료했고 캡처는 모두 `complete`로 기록됐습니다. 마감 시 열린 에피소드와 처리 중인 명령은 0건입니다.

| 시작 요청 KST | 전이 0 준비 KST | 로컬 저장 완료 KST | 직접 이동 | 전이 | 로컬 원본 |
| --- | --- | --- | ---: | ---: | ---: |
| 07:24:22 | 07:26:59 | 11:30:14 | 843 | 3,494 | 9.67 GB |
| 11:31:18 | 11:32:04 | 15:54:29 | 1,009 | 4,992 | 15.17 GB |

클린 서버의 L40S에서 Isaac Sim GPU 스모크 테스트를 통과한 뒤 기존 소유자 전용 Site를 연결했습니다. 첫 시작 때 Site로 전이 0과 카메라 5개를 확인했습니다. [실행 소스 커밋 `42171ef`](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/commit/42171ef1ea821d730efc8c2181a00c48ad96f77a)

두 HDF5 캡처의 8,486전이가 모두 데이터 검증을 통과했습니다. 검증 항목에는 파일 체크섬, 행동과 관측의 일치, 0.05초 간격, 물리 틱과 관측의 연속성, 종료 표지가 포함됩니다.

## 비공개 백업

두 원본 묶음 총 **24.84 GB**를 비공개 Hugging Face에 보존했습니다. 각 고정 리비전에서 에피소드 매니페스트를 다시 받아 로컬 바이트와 일치하는 것을 확인했고, 원격 `raw.tar`의 크기와 SHA-256도 업로드 영수증과 일치했습니다.

| 전이 | 원본 묶음 | 백업 검증 KST | 비공개 HF 고정 리비전 |
| ---: | ---: | --- | --- |
| 3,494 | 9.67 GB | 11:32:22 | [`afcafda`](https://huggingface.co/datasets/leonayoon/phyrc-interactive-episodes-v1/tree/afcafda5238f0ea7a32b6e62b6d931df8696d69e/episodes/episode-c506fee15d824ffd97936a5d3a7ff827) |
| 4,992 | 15.17 GB | 15:57:43 | [`3af9ff9`](https://huggingface.co/datasets/leonayoon/phyrc-interactive-episodes-v1/tree/3af9ff945e865f0a5ca372e8faf95cf3ce1e9c82/episodes/episode-14494157d99f49e281025df448553eeb) |

## 다음 수집

새 GPU 서버에서 GitHub `main`으로 수집기를 준비합니다. 작업 계정에서 Hugging Face 브라우저 인증을 마치고 비공개 데이터셋 쓰기 권한을 확인합니다. 기존 소유자 전용 Site를 새 서버에 연결한 뒤 공식 체크포인트 3, 마찰 0.5에서 새 에피소드를 엽니다. 전이 0과 카메라 5개를 확인한 뒤 이어서 조작합니다. [브라우저 인증](../active/episode-studio.ko.md#hugging-face-브라우저-인증) · [서비스 실행과 Site 재연결](../active/episode-studio.ko.md#서비스-실행)
