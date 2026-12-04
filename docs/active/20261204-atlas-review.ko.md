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
