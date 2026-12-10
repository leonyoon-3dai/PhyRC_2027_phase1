> **보관 기록** · E00–E36과 11월 16일 사용자 교정 시연의 영상·계보를 찾는 색인입니다. 현재 서버 작업은 새 계획과 수집 절차에서 시작합니다. [현재 메인](../README.md) · [새 실험 계획](active/experiment.md) · [새 서버 수집 절차](active/collection.md) · [보관 목차](ARCHIVE.md)

# 시연 목록

**현재 세션 종료:** `20261116-astra-m1-checkpoint-001` 120전이와 후속 `20261116-astra-right-hand-hold10-001` 135전이를 정상 마감했다. 후속 기록은110 replay+25 new, 새9 act·10호출이다. [각 움직임의 명령·효과·GIF](collection/reviews/20261116-user-guided-movement-ledger.ko.md) · [마감·검증 상태](project/STATUS.md) · [다음 양손 걸침 계획](COLLECTION_PLAN.md). 다음 전략은 아직 실행하지 않았다.


**[2026-11-14 세션의 영상·실패 분석 모음](collection/reviews/20261114-session-review.ko.md)**에서 E28–E32 영상과 시도별 판단을 바로 검토할 수 있습니다.

[메인](../README.md) | [시연 목록](EPISODES.md) | [다음 수집](COLLECTION_PLAN.md) | [Astra 코드](ASTRA.md) | [클린 서버](OPERATIONS.md)

**아래 E00–E36 표는 앞선 배치의 정상 마감과 연결·수집 실패를 함께 보존합니다.** 당시 마지막 E36은 최대20개 중11결정(10 act+finish)·933전이·QC933/933으로 정상 마감했습니다. 로컬5/50은 prefix 중의 픽업5이며 새 득점0·착의0·success=false입니다. 공개 시각 검토와 고정 백업155개 manifest 파일 검증도 완료했습니다. **해당 배치는 E36으로 종료했으며 당시 E37–E39는 취소했습니다.** 09:29 UTC의 최대5회 추가 승인은 이후 중지 지시에 따라 E35·E36 두 번으로 마감했습니다. [현재 상태](project/STATUS.md) / [재정비 계획](collection/research/2026-11-14-collection-system-redesign.ko.md). 과거 재정비 문서는 당시 제안이며 현재 guided 구현·검증은 STATUS를 따릅니다. E번호는 독립 성공 시연 수가 아닙니다.

## 이번 사용자 교정 시연 · 두 실행 정상 마감

| 실행 | 출발·결과 | 기록과 자료 |
|---|---|---|
| `20261116-astra-m1-checkpoint-001` | E36 재생에서 만든 근사 슬롯, 사용자 방향 교정. raw0·소매 통과 미확인 | 38 act·120전이, QC120/120·비공개 고정 백업 검증. [요약](collection/attempts/20261116-astra-m1-checkpoint-001/README.ko.md) · [구간별 GIF](gallery/20261116-m1-guided-segments/README.ko.md) |
| `20261116-astra-right-hand-hold10-001` | 같은 초기slot+M1 앞110행동 재생 후 R0만 접근 명령. R1도 실제 이동; 두 줄무늬·소매 통과 미확인, raw0 | 9 act·135전이=110 replay+25 new. [마감·QC·백업](collection/attempts/20261116-astra-right-hand-hold10-001/README.ko.md) · [복귀·접근 GIF](gallery/20261116-right-hand-hold10/README.ko.md) |

과거 E37–E39 취소는 이전 배치의 이력이다. 위 run은 이후 사용자가 새로 승인한 슬롯 기반 시연이며, 기존 E번호를 다시 부여하지 않았다.

## 대표 장면

사진을 누르면 해당 MP4가 열립니다. 전체 overview 영상과 원본 기록은 아래 표에서 바로 확인할 수 있습니다.

<table>
<tr>
<td width="33%" valign="top"><strong>사람 직접 조작</strong><br>
<a href="collection/README.ko.md#human"><img src="project/assets/visual-20261027/human-demo-t20.jpg" width="300" alt="사람 직접 조작: 집기·들기·운반 일부"></a><br>
집기·들기·운반 일부<br><a href="collection/README.ko.md#human">MP4</a> / <a href="gallery/20261026-human-pickup-transport.ko.md">장면 분석</a></td>
<td width="33%" valign="top"><strong>E05 첫 픽업</strong><br>
<a href="collection/attempts/20261106-astra-pickup-hold5-001/README.ko.md#recording"><img src="collection/milestones/20261106-astra-pickup-hold5-001/images/pickup-5-step-000246-overview.png" width="300" alt="E05 첫 픽업: 유지 시간을 확보해 픽업 5점"></a><br>
유지 시간을 확보해 픽업 5점<br><a href="collection/attempts/20261106-astra-pickup-hold5-001/README.ko.md#recording">MP4</a> / <a href="gallery/20261106-astra-pickup-hold5-001.ko.md">장면 분석</a></td>
<td width="33%" valign="top"><strong>E07 공동 운반</strong><br>
<a href="gallery/videos/grasp.md#v-20261106-astra-coordinated-fresh-001-multiview"><img src="collection/milestones/20261106-astra-coordinated-fresh-001/images/approach-step-000700-overview.png" width="300" alt="E07 공동 운반: 두 로봇이 함께 들고 마네킹에 접근"></a><br>
두 로봇이 함께 들고 마네킹에 접근<br><a href="gallery/videos/grasp.md#v-20261106-astra-coordinated-fresh-001-multiview">MP4</a> / <a href="gallery/20261106-astra-coordinated-fresh-001.ko.md">장면 분석</a></td>
</tr>
<tr>
<td width="33%" valign="top"><strong>E16 지지·재파지</strong><br>
<a href="gallery/videos/grasp.md#v-20261106-e16-regrasp"><img src="gallery/assets/20261106-e16-regrasp/preview.gif" width="300" alt="E16 지지·재파지: 한쪽 지지와 국소 천 동행 비교"></a><br>
한쪽 지지와 국소 천 동행 비교<br><a href="gallery/videos/grasp.md#v-20261106-e16-regrasp">MP4</a> / <a href="gallery/20261106-astra-support264-002.ko.md">장면 분석</a></td>
<td width="33%" valign="top"><strong>E25 새 경계 잡기</strong><br>
<a href="gallery/videos/arm.md#v-20261107-e25-rim-regrasp"><img src="gallery/assets/20261107-e25-rim-regrasp/preview.gif" width="300" alt="E25 새 경계 잡기: 실제 열기·위치 변경·재닫기"></a><br>
실제 열기·위치 변경·재닫기<br><a href="gallery/videos/arm.md#v-20261107-e25-rim-regrasp">MP4</a> / <a href="gallery/20261107-astra-opposing563-named-001.ko.md">장면 분석</a></td>
<td width="33%" valign="top"><strong>E27 운반·팔 접근</strong><br>
<a href="gallery/videos/arm.md#v-20261107-e27-arm-approach"><img src="gallery/assets/20261107-e27-arm-approach/preview.gif" width="300" alt="E27 운반·팔 접근: 새 파지로 운반; 소매 통과는 미확인"></a><br>
새 파지로 운반; 소매 통과는 미확인<br><a href="gallery/videos/arm.md#v-20261107-e27-arm-approach">MP4</a> / <a href="gallery/20261107-astra-regrasp698-progress-named-001.ko.md">장면 분석</a></td>
</tr>
</table>

사람 시연은 **2,225전이 / 111.25로봇초**의 부분 기록입니다. 로봇별 분할 화면은 **왼쪽 robot_1, 오른쪽 robot_0**, 위 head / 아래 wrist 순서이며 픽셀을 좌우 반전하지 않습니다. [표시 규칙과 변환 출처](gallery/ROBOT_LAYOUT.ko.md)

## E00–E36 전체 자료

**전이 1개는 관측→행동→다음 관측의 0.05초 기록**입니다. 표의 길이는 재실행과 새 구간을 합친 로봇 시간이며 모델 호출 수·실제 대기 시간이 아닙니다. MP4 배속과 마지막 `next_obs`는 각 기록에서 확인합니다.

| ID | 변경과 관측 | 직접 출발점 | 전이 / 로봇초 | 자료 |
|---|---|---|---:|---|
| E00 | 첫 접근·닫기·시험 들기; 0점 | 새 환경 | 167 / 8.35 | [MP4](collection/attempts/20261106-astra-dressing-001/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-dressing-001/images/final-overview.png) / [원본](collection/attempts/20261106-astra-dressing-001/manifest.json) |
| E01 | 호출 시간·사용량 계측; 연결 시험 | 연결 시험 | 3 / 0.15 | [MP4](collection/attempts/20261106-exec-metering-wiring-001/README.ko.md#recording) / [화면](collection/attempts/20261106-exec-metering-wiring-001/images/final-overview.png) / [원본](collection/attempts/20261106-exec-metering-wiring-001/manifest.json) |
| E02 | AppServer 호환성 실패; 수용 응답 0 | 연결 시험 | — | 영상 없음 / [호환성 기록](collection/experiments/2026-11-06-app-server-probe.ko.md) |
| E03 | 한 응답의 고정 행동 3개; 연결 시험 | 연결 시험 | 3 / 0.15 | [MP4](collection/attempts/20261106-exec-plan3-wiring-001/README.ko.md#recording) / [화면](collection/attempts/20261106-exec-plan3-wiring-001/images/final-overview.png) / [원본](collection/attempts/20261106-exec-plan3-wiring-001/manifest.json) |
| E04 | 들기 유지 2.9초; 0점 | 새 환경 | 168 / 8.40 | [MP4](collection/attempts/20261106-astra-pickup-plan2-001/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-pickup-plan2-001/images/final-overview.png) / [원본](collection/attempts/20261106-astra-pickup-plan2-001/manifest.json) |
| E05 | 유지 여유를 두어 첫 픽업 5점 | 새 환경 | 253 / 12.65 | [MP4](collection/attempts/20261106-astra-pickup-hold5-001/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-pickup-hold5-001/images/final-overview.png) / [원본](collection/attempts/20261106-astra-pickup-hold5-001/manifest.json) |
| E06 | E05 이후 이어가기; 픽업 5점 유지 | E05 / 253 | 386 / 19.30 | [MP4](collection/attempts/20261106-astra-dressing-continue-001/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-dressing-continue-001/images/final-overview.png) / [원본](collection/attempts/20261106-astra-dressing-continue-001/manifest.json) |
| E07 | 두 로봇 공동 들기·운반; 픽업 5점 | 새 환경 | 1,067 / 53.35 | [MP4](collection/attempts/20261106-astra-coordinated-fresh-001/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-coordinated-fresh-001/images/final-overview.png) / [원본](collection/attempts/20261106-astra-coordinated-fresh-001/manifest.json) |
| E08 | 설정 누락으로 시작 실패 | E07 / 700 예정 | 0 / 0.00 | 영상 없음 / [시작 실패 기록](collection/experiments/2026-11-06-continuation-startup-retry.ko.md) |
| E09 | 중지 중 파일 미완료; QC 실패 | E07 / 700 목표<br>140까지 재실행 | 141 / 7.05 | [부분 MP4](collection/attempts/20261106-astra-coordinated-branch700-002/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-coordinated-branch700-002/images/final-overview.png) / [원본](collection/attempts/20261106-astra-coordinated-branch700-002/manifest.json) |
| E10 | 소매 식별·접근 분기 | E07 / 700 | 750 / 37.50 | [MP4](collection/attempts/20261106-astra-sleeve-branch700-003/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-sleeve-branch700-003/images/final-overview.png) / [원본](collection/attempts/20261106-astra-sleeve-branch700-003/manifest.json) |
| E11 | 과거 RGB를 첫 판단에 추가 | E07 / 700 | 777 / 38.85 | [MP4](collection/attempts/20261106-astra-sleeve-history-001/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-sleeve-history-001/images/final-overview.png) / [원본](collection/attempts/20261106-astra-sleeve-history-001/manifest.json) |
| E12 | 몸통 밑단을 통한 진입 경로 | E07 / 700 | 781 / 39.05 | [MP4](collection/attempts/20261106-astra-hem-route-001/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-hem-route-001/images/final-overview.png) / [원본](collection/attempts/20261106-astra-hem-route-001/manifest.json) |
| E13 | 현재 손목 depth 패널 추가 | E07 / 700 | 810 / 40.50 | [MP4](collection/attempts/20261106-astra-hem-depth-001/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-hem-depth-001/images/final-overview.png) / [원본](collection/attempts/20261106-astra-hem-depth-001/manifest.json) |
| E14 | 동작 뒤 중립 대기 추가 | E07 / 700 | 721 / 36.05 | [MP4](collection/attempts/20261106-astra-hem-settle-001/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-hem-settle-001/images/final-overview.png) / [원본](collection/attempts/20261106-astra-hem-settle-001/manifest.json) |
| E15 | 더 이른 단계에서 층·입구 준비 | E07 / 264 | 611 / 30.55 | [MP4](collection/attempts/20261106-astra-opening264-001/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-opening264-001/images/final-overview.png) / [원본](collection/attempts/20261106-astra-opening264-001/manifest.json) |
| E16 | 순차 지지·R0 재파지; 최종 0점 | E07 / 264 | 516 / 25.80 | [MP4](collection/attempts/20261106-astra-support264-002/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-support264-002/images/final-overview.png) / [원본](collection/attempts/20261106-astra-support264-002/manifest.json) |
| E17 | 다른 낮은 경계 재파지·공동 들기 | E16 / 352 | 452 / 22.60 | [MP4](collection/attempts/20261106-astra-layer352-001/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-layer352-001/images/final-overview.png) / [원본](collection/attempts/20261106-astra-layer352-001/manifest.json) |
| E18 | 공개 픽셀 깊이 질의·운반 | E16 / 470 | 928 / 46.40 | [MP4](collection/attempts/20261106-astra-guide470-depth-001/README.ko.md#recording) / [화면](collection/attempts/20261106-astra-guide470-depth-001/images/final-overview.png) / [원본](collection/attempts/20261106-astra-guide470-depth-001/manifest.json) |
| E19 | 이름 기반 행동·접근과 복구 | E18 / 801 | 932 / 46.60 | [MP4](collection/attempts/20261107-astra-entry801-named-001/README.ko.md#recording) / [화면](collection/attempts/20261107-astra-entry801-named-001/images/final-overview.png) / [원본](collection/attempts/20261107-astra-entry801-named-001/manifest.json) |
| E20 | 목 후보 두 곳 재파지; 최종 0점 | E18 / 470 | 726 / 36.30 | [MP4](collection/attempts/20261107-astra-neckline470-named-001/README.ko.md#recording) / [화면](collection/attempts/20261107-astra-neckline470-named-001/images/final-overview.png) / [원본](collection/attempts/20261107-astra-neckline470-named-001/manifest.json) |
| E21 | 높은 접근·하강·테이블 복귀 | E18 / 470 | 1,111 / 55.55 | [MP4](collection/attempts/20261107-astra-overhead470-named-001/README.ko.md#recording) / [화면](collection/attempts/20261107-astra-overhead470-named-001/images/final-overview.png) / [원본](collection/attempts/20261107-astra-overhead470-named-001/manifest.json) |
| E22 | 작은 전진·시점 보정 | E18 / 787 | 813 / 40.65 | [MP4](collection/attempts/20261107-astra-probe787-named-001/README.ko.md#recording) / [화면](collection/attempts/20261107-astra-probe787-named-001/images/final-overview.png) / [원본](collection/attempts/20261107-astra-probe787-named-001/manifest.json) |
| E23 | 방향·높이 변경과 손·전완 재노출 | E18 / 787 | 1,180 / 59.00 | [MP4](collection/attempts/20261107-astra-progress787-named-001/README.ko.md#recording) / [화면](collection/attempts/20261107-astra-progress787-named-001/images/final-overview.png) / [원본](collection/attempts/20261107-astra-progress787-named-001/manifest.json) |
| E24 | 같은 파지로 추가 접근·부분 복구 | E23 / 1179 | 1,610 / 80.50 | [MP4](collection/attempts/20261107-astra-progress1179-named-001/README.ko.md#recording) / [화면](collection/attempts/20261107-astra-progress1179-named-001/images/final-overview.png) / [원본](collection/attempts/20261107-astra-progress1179-named-001/manifest.json) |
| E25 | R1 열기→새 경계→닫기; 국소 천 동행 | E18 / 563 | 698 / 34.90 | [MP4](collection/attempts/20261107-astra-opposing563-named-001/README.ko.md#recording) / [화면](collection/attempts/20261107-astra-opposing563-named-001/images/final-overview.png) / [원본](collection/attempts/20261107-astra-opposing563-named-001/manifest.json) |
| E26 | 기존 파지로 다른 손·접근면 비교 | E18 / 787 | 1,139 / 56.95 | [MP4](collection/attempts/20261107-astra-hand-swap787-named-001/README.ko.md#recording) / [화면](collection/attempts/20261107-astra-hand-swap787-named-001/images/final-overview.png) / [원본](collection/attempts/20261107-astra-hand-swap787-named-001/manifest.json) |
| E27 | E25 새 파지로 운반·팔 접근 | E25 / 698 | 1,159 / 57.95 | [MP4](collection/attempts/20261107-astra-regrasp698-progress-named-001/README.ko.md#recording) / [화면](collection/attempts/20261107-astra-regrasp698-progress-named-001/images/final-overview.png) / [원본](collection/attempts/20261107-astra-regrasp698-progress-named-001/manifest.json) |
| E28 | 새 측면 접근 전략; 파지·들기·운반·손 접근, 픽업 5점·착의 0 | 새 환경 / replay 0 | 739 / 36.95 | [MP4](collection/attempts/20261113-astra-side-hem-fresh-001/README.ko.md#recording) / [화면](collection/attempts/20261113-astra-side-hem-fresh-001/images/final-overview.png) / [원본](collection/attempts/20261113-astra-side-hem-fresh-001/manifest.json) |
| E29 | 후반 최대20결정 중10 act+1 finish로 조기 마감; 새 구간 득점0 | E28 / 738 | 834 / 41.70 | [추가 구간](gallery/videos/late.md#v-20261113-e29-extra-decisions-738-834) / [전체 MP4](collection/attempts/20261113-astra-side-hem738-continue20-001/README.ko.md#recording) / [리뷰](collection/reviews/20261113-astra-side-hem738-continue20-001.ko.md) / [원본](collection/attempts/20261113-astra-side-hem738-continue20-001/manifest.json) |
| E30 | 같은 손의 낮춤·대각 방향·조건부 올림을 분리;18 act+1 finish, 새 득점0 | E28 / 738 | 915 / 45.75 | [추가 구간](gallery/videos/late.md#v-20261113-e30-diagonal-738-915) / [전체 MP4](collection/attempts/20261113-astra-diagonal738-001/README.ko.md#recording) / [리뷰](collection/reviews/20261113-astra-diagonal738-001.ko.md) / [원본](collection/attempts/20261113-astra-diagonal738-001/manifest.json) |
| E31 | 더 이른 접근에서 같은 대각선 전략;16 act+1 finish, 새 득점0 | E28 / 682 | 830 / 41.50 | [추가 구간](gallery/videos/late.md#v-20261113-e31-diagonal-682-830) / [전체 MP4](collection/attempts/20261113-astra-diagonal682-001/README.ko.md#recording) / [리뷰](collection/reviews/20261113-astra-diagonal682-001.ko.md) / [원본](collection/attempts/20261113-astra-diagonal682-001/manifest.json) |
| E32 | 중앙 자유 구간·운반·같은 손 접근; **capture/file 불완전·전체 QC 실패** | E28 /380 |758 /37.90 | [진단 리뷰·공개 RGB](collection/reviews/20261113-astra-central380-001.ko.md) / [실패·보존 기록](project/sessions/20261114-e32-incomplete.ko.md) |
| E33 | 가운데 파지 준비·양측 순차 재파지;20 act,0/50·손 접근 미실행·QC 통과 | E28 /264 |471 /23.55 | [전체 MP4](collection/attempts/20261114-astra-middle-grip264-001/README.ko.md#recording) / [리뷰](collection/reviews/20261114-astra-middle-grip264-001.ko.md) / [원본](collection/attempts/20261114-astra-middle-grip264-001/manifest.json) |
| E34 | 파지 유지·들기·운반·같은 손 근처 짧은 하강;20 act,5/50·착의0·QC 통과 | E33 /470 |836 /41.80 | [페이지에서 GIF 보기](gallery/20261114-e34-overview/README.ko.md) / [전체 MP4](collection/attempts/20261114-astra-middle-grip470-retain-001/README.ko.md#recording) / [리뷰](collection/reviews/20261114-astra-middle-grip470-retain-001.ko.md) / [원본](collection/attempts/20261114-astra-middle-grip470-retain-001/manifest.json) |
| E35 | 넓은 아래 자유구간·같은 손목 측면 접근 비교;18 act+finish, 새 득점0·QC 통과 | E34 /723 |983 /49.15 | [페이지에서 GIF 보기](gallery/20261114-e35-overview/README.ko.md) / [전체 MP4](collection/attempts/20261114-astra-wide-hem723-001/README.ko.md#recording) / [리뷰](collection/reviews/20261114-astra-wide-hem723-001.ko.md) / [원본](collection/attempts/20261114-astra-wide-hem723-001/manifest.json) |
| E36 | 현재 근접 형상·같은 손목 정렬 후 몸쪽 진행 비교;10 act+finish, 새 득점0·QC 통과 | E34 /835 |933 /46.65 | [페이지에서 GIF 보기](gallery/20261114-e36-overview/README.ko.md) / [전체 MP4](collection/attempts/20261114-astra-wrist-body835-001/README.ko.md#recording) / [리뷰](collection/reviews/20261114-astra-wrist-body835-001.ko.md) / [원본](collection/attempts/20261114-astra-wrist-body835-001/manifest.json) |

E09·E32는 불완전 원본을 보존한 기록으로 학습·정상 재실행 출처에서 제외합니다. E10–E27 중 E16·E20을 제외한 시도의 최종 원점수는 5점이며, **정상 평가한 과제 시연의 착의 득점은 모두 0**입니다. 파지·시야 개선을 소매 통과나 추가 득점으로 해석하지 않습니다.

## 분기와 원본

`E18 / 787`은 **E18의 행동 787개를 새 환경에서 재실행한 뒤 분기**했다는 뜻입니다. 정확한 천 상태 checkpoint가 아닙니다. E04·E05·E07의 이전 시도 링크는 개발 순서이며, 세 실행은 행동 prefix 없이 새 환경에서 시작했습니다.

- E04–E06은 픽업 방법 그룹입니다. E06의 픽업은 E05 행동 재실행 중 얻었습니다.
- E07에서 파생된 E27까지의 재실행 분기는 같은 `source_group` 계보입니다. 인접 프레임과 공통 prefix를 독립 성공 표본이나 별도 검증 출처로 세지 않습니다.
- **E25→E27**은 새 파지의 후속입니다. **E26은 E18/787의 별도 분기**이며 E25 파지를 이어받지 않았습니다.
- **E29는 E28/738의 직접 후속**입니다. 738재실행+42모델 행동+54정착, 종료 중립0이며 픽업5점은 재실행 중 다시 얻었습니다. E28과 독립 성공 시연으로 세지 않습니다.
- **E33→E34는 E28의 같은 계보입니다.** E33은 E28/264에서 준비했고 E34는 E33/470에서 파지를 유지한 후속입니다. E34의 새366전이는245모델+120정착+1종료 중립이며 픽업5는 새 구간에서 발생했습니다. 손목 걸침·소매 통과 성공과는 별개입니다.
- **E35는 E34/723의 직접 분기이며 E28의 같은 계보입니다.** 723재실행+158모델+102정착=983전이이며 새260전이의 추가 득점은0입니다.19번째 결정은 물리0의finish이며 남은1개를 다음 run에 합산하지 않습니다.
- **E36은 E34/835의 직접 분기이며 E35의 후속 상태가 아닙니다.** 835재실행+50모델+48정착=933전이이며 새98전이의 추가 득점은0입니다.11번째 결정은 물리0의finish이며 남은9개는 이월하지 않습니다. E36 뒤 수집을 종료했습니다.
- **E28은 새 reset의 별도 계보** `20261113-astra-side-hem-fresh-001`입니다. E27/928에서 이어간 실행이 아니며, E28 내부의 경계와 후속 prefix 분기는 같은 E28 계보로 묶습니다.

[실행·출발점·방법 정본 JSON](collection/catalog/catalog.v1.json) / [경계별 근거](collection/catalog/README.ko.md) / [추가 연결 시험과 상세 이력](project/HISTORY.ko.md)

## E34 이후 재개와 연구 범위

E33은 검증된 E28/264에서 가운데 파지 전략을 실행했고 E34는 E33/470에서 들기·운반·짧은 하강을 시험했습니다. 당시 E34 뒤 중지·E35 취소 이력은 보존합니다. 이후 사용자가 정리본 선게시와 최대5회 추가 시연을 승인했고 첫 E35를 E34/723에서 정상 마감했습니다. 마지막 E36은 E34/835에서 정상 마감했고 수집을 종료했습니다. E37–E39는 취소했으며 E32의 어떤 경계도 정상 출발점으로 승격하지 않습니다.

종전 E28/632·새 history588/614·중앙 전략 안은 [역사적 미실행 후보](collection/research/2026-11-14-e33-central632-direction.ko.md)로 보존합니다. [전체 경험과 연구를 연결한 수집 시스템 재정비 계획](collection/research/2026-11-14-collection-system-redesign.ko.md)은 후속 설계 자료입니다. E35·E36은 기존 수집 경로와 선택형 전략으로 진행했습니다. 수집은 종료했고 새 시스템 개편·학습은 수행하지 않았습니다.

[마감 범위와 과거 실행 조건](COLLECTION_PLAN.md) / [현재 상태](project/STATUS.md)
