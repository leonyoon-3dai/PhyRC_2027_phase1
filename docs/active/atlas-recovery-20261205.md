# 12월 5일 Atlas 시연 종료와 클린 서버 인계

2026년 12월 5일 01:54 KST에 양쪽 시연을 종료하고 수집 상태를 `drained`로 저장했습니다. 최종 원장에는 고유 실행 343건과 캡처 검증 통과 287건이 있습니다. 재시도는 서로 다른 실행 ID로 원장에 보존됩니다.

| 레인 | 마지막 실행 | 검증된 종료 전이 | 마지막 동작 |
| --- | --- | ---: | --- |
| 좌측 | `atlas-demo0295-a01` | 52 | 양쪽 파지를 유지하며 R0 팔만 6.1 mm 하강 |
| 우측 | `atlas-demo0304-a01` | 102 | R1 팔 7.1 mm 상승과 R0 팔 12.1 mm 하강을 동시에 수행하고 종료 지시를 반영 |

비공개 Hugging Face 브랜치 `atlas-final-20261204`의 고정 리비전 `4cc11d71f9b7f620b69dab765408ac619ede08c5`에 매니페스트 항목 41,440개를 보존했습니다. `output/atlas/next-session.json`에는 두 종료 슬롯, 수령증, 마지막 프레임의 SHA-256을 기록했습니다. 두 레인 모두 새 동작 승인 대기 상태입니다. [고정 백업](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/tree/4cc11d71f9b7f620b69dab765408ac619ede08c5) · [다음 세션 인계](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas/blob/4cc11d71f9b7f620b69dab765408ac619ede08c5/output/atlas/next-session.json) · [관제실 종료 갤러리](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/)

새 GPU 서버에서 비공개 데이터셋에 로그인하고 다음 명령을 실행합니다. 데이터 복원과 검증이 끝나면 두 레인은 시작 보류 상태로 남습니다. GPU 런타임 준비와 관제실 재연결은 표준 서버 절차를 따릅니다. [서버 복원과 재개](atlas-server.ko.md) · [관제실 HTTPS 재연결](atlas-observatory.ko.md#클린-서버와-https-연결)

```bash
git clone --branch main https://github.com/leonyoon-3dai/PhyRC_2027_phase1.git
cd PhyRC_2027_phase1
python3 participant/ops/atlas_clean_server.py restore --data-only \
  --backup-branch atlas-final-20261204 \
  --revision 4cc11d71f9b7f620b69dab765408ac619ede08c5
python3 participant/ops/atlas_clean_server.py verify
```

다음 시연을 시작할 때는 사용자가 출발 자세와 동작을 지정한 뒤 `python3 participant/ops/atlas_clean_server.py resume`으로 수집 감독 서비스를 준비합니다. 이전 시점의 12월 4일 백업도 고정 리비전으로 복원할 수 있습니다. [12월 4일 복구 기록](atlas-recovery-20261204.md)
