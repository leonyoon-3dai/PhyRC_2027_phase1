# 발표 구성 · 두 로봇의 착의에서 제조용 시트 조작까지

[Data Pipeline](README.md) / [영상 재생과 원본 자료](visuals.ko.md)

다음 여덟 장은 기존 PPT에 옮겨 쓸 수 있는 발표안이다. 각 장의 **굵은 한 문장**을 본문에 넣고, 그림을 눌러 원본을 열면 된다. ‘실측’은 저장된 시연이나 명시한 CPU 검사에서 확인한 결과다. 마지막 장은 후속 실험 설계다.

## 1. 과제와 수집 목표

**두 로봇이 같은 셔츠의 서로 다른 곳을 잡고 입히려면, 옷이 보인 순간부터 실제로 지지한 순간까지 동작의 순서를 기록해야 한다.**

[<img src="../table-pickup-pilot/media/data-studio-stages.jpg" width="440" alt="사람이 조작한 세 시연에서 테이블 접근, 집게 근처의 옷단, 들려 올라간 옷단의 실제 장면">](../table-pickup-pilot/media/data-studio-stages.jpg)

**발표자 메모 · 실측.** 왼쪽에서 오른쪽으로 보면 상판 위 옷을 찾고, 손목 시야를 옷단에 맞추고, 집게를 올렸을 때 천이 따라온다. 접근·양측 파지·뒤집기·손목 착의·팔꿈치 착의에는 각각 다른 관측 근거가 필요하다. [사람이 조작한 시뮬레이션 영상](../collection/README.ko.md#studio) · [다섯 단계의 판정 기준](../initial-experiment/evaluation.ko.md)

## 2. 학습 표본 한 행

**다섯 가상 카메라가 촬영한 관측 572를 실제 양팔 명령과 0.05초 뒤의 다음 관측에 연결했다.**

[<img src="assets/rgbd-action-sample.png" width="590" alt="5대 카메라의 RGB와 전체 깊이 화면, 표본 572의 명령과 전후 물리틱">](assets/rgbd-action-sample.png)

**발표자 메모 · 실측.** 영상 28.60초에서 R1은 뒤로 이동하며 팔을 수축하도록 두 축에 −1을 명령했다. 다른 16개 축의 명령은 0이었다. 기록 시계는 물리틱 6,864에서 6,876으로 이어졌다. 이 예제는 전체 1,142개 전이에서 상태·행동 일치와 관측 연속성을 검사했다. [행동 CSV](../examples/teleop/demo_0_actions.csv) · [영상과 관측의 색인](../examples/teleop/video_frame_index.csv) · [검증 결과](../examples/teleop/validation.json)

## 3. 변형체 물리와 반복 배치

**같은 시드가 같은 테이블을 고르는지와 두 집게가 같은 시작 자세에서 천을 계속 지지하는지를 따로 검증했다.**

[<img src="../initial-experiment/media/physical-grasp-starts.jpg" width="560" alt="두 개발 배치에서 양 집게가 서로 겹치지 않는 천 부분을 지지한 시작 자세">](../initial-experiment/media/physical-grasp-starts.jpg)

**발표자 메모 · 실측.** CPU에서 공식 배치 선택기에 256개 시드를 두 번 넣었고, 테이블 번호가 256/256개 모두 일치했다. 첫 회의 네 테이블 빈도는 59·74·69·54였다. 그림은 별도 물리 재생이다. 개발 배치 두 개에서 좌우 집게가 서로 겹치지 않는 천 꼭짓점 48개씩을 1.30초와 1.45초 동안 유지했다. 접촉 재질과 마찰 조건도 기록해 재현 근거로 남겼다. [배치 선택 원자료](assets/placement-audit.json) · [개발 시작 자세의 물리 기록](../initial-experiment/start-states.json) · [강체·변형체·재질 설정](simulation-and-transfer.ko.md)

## 4. 2D 후보의 3D 의미

**유효한 깊이를 얻은 두 픽셀도 가림 때문에 같은 천 조각을 가리킬 수 있다.**

[<img src="assets/rgbd-surface.ko.png" width="590" alt="공개 RGB-D에서 후보 픽셀과 표면 대응을 확인한 실제 장면과 주석">](assets/rgbd-surface.ko.png)

**발표자 메모 · 실측.** 세 장에서 선택한 후보 여섯 개 모두 중심 깊이는 유효했다. 그런데 관측 2의 좌우 후보가 같은 천 조각에 놓였고, 여섯 후보 중 두 개는 주변 깊이 편차도 재검토 대상이었다. 픽셀은 유효 마스크와 내부행렬 K로 카메라 좌표에 역투영한다. 서로 다른 가장자리를 제대로 찾았는지는 원본 영상과 후속 동작으로 따로 확인한다. [관측 2의 후보 표시](../collection/assets/20261106-b1b-color-depth-roi/obs00002-robot_0_head-annotation.svg) · [여섯 후보의 수치](../collection/assets/20261106-b1b-color-depth-roi/result.json) · [광축 깊이와 좌표계 검사](../collection/experiments/2026-11-06-b1-depth-sanity.ko.md)

## 5. 데이터 구성과 분할

**선별한 A 학습 전이 6,658개 중 5,440개(81.7%)가 Studio에서 왔고, 검증에는 별도 시연의 2,000개 전이를 사용했다.**

[<img src="assets/selection-coverage.ko.png" width="590" alt="A 선별 자료의 출처별 전이 수와 과제별 증거 범위">](assets/selection-coverage.ko.png)

**발표자 메모 · 실측.** 81.7%의 분모는 **학습 전이 수**다. 나머지는 Atlas 1,041개와 Pilot 177개다. 학습 파일은 시연 10개지만 초기 배치를 공유한 분기를 묶으면 계보가 8개다. 그래서 장면 다양성과 검증 독립성은 행 수와 별도로 확인한다. [원본·구간·분할 목록](../initial-experiment/selection.json) · [선별 근거와 계보](collection.ko.md)

## 6. 실패를 교정 후보로 남기는 방법

**시연 44에서는 후퇴 도중 옷단이 먼저 빠졌고, 그 뒤 재파지를 위한 집게 열림 명령이 나왔다.**

[<img src="assets/grasp-release-review.png" width="590" alt="10.55초부터 20.00초까지 이탈과 재파지를 추적한 네 시점">](assets/grasp-release-review.png)

**발표자 메모 · 실측.** 10.55초에는 집게와 함께 올라가던 밑단이 11.30초에 턱 아래로 빠져 보인다. 열림 명령은 11.30–11.60초에 이어진다. 종료 시 밑단은 다시 들렸고, 기술 검사는 400/400전이를 통과했으며 최종 로컬 원점수는 0/50이었다. 다음 수집에서 시험할 동작은 후퇴 중 파지 유지와 이탈 후 재파지다. [네 장면의 명령·판독 근거](../gallery/20261127-demo44-45-branches/README.md) · [실제 시연 44 영상](../gallery/assets/20261127-demo44-full/event.mp4)

## 7. 학습 결과와 증강 실험

**SmolVLA의 A 학습에서 검증 행동 오차가 줄었고, 증강이 실제 조작을 개선하는지는 같은 보류 배치에서 A와 B를 재실행해 평가한다.**

[<img src="../initial-experiment/media/A-smol-training.png" width="560" alt="기존 선별 데이터로 학습한 SmolVLA의 검증 행동 오차와 집게 명령 곡선">](../initial-experiment/media/A-smol-training.png)

**발표자 메모 · A 실측.** 고정한 검증 2,000행에서 가중 평균제곱오차는 학습 전 0.08641, 채택한 1,600번째 업데이트에서 0.04676이었다. 중립 명령의 오차는 0.03464였고, 실제 집게 열림·닫힘 사건은 104개 중 18개를 맞혔다. 이 지표가 어떤 동작을 놓쳤는지 보여 준다. [학습 수치와 체크포인트 해시](../initial-experiment/media/A-smol-training.json)

**발표자 메모 · B 설계.** A 개발 실패를 분석한 뒤 새 학습 배치에서 교정 동작을 실제 실행하고, 검수한 신규 전이만 추가한다. 두 VLA의 학습 예산은 조건마다 시작 시점 25,600회 샘플링으로 고정하고, 정식 비교는 세 모델 모두 같은 단계·시드에서 물리 점수와 독립 영상 판독을 기록한다. 발표 시점의 완료 수는 결과 페이지에서 확인한다. [증강 검증 절차](quality-and-generation.ko.md) · [A/B 짝비교 현황](../initial-experiment/paired-results.md)

## 8. 제조용 유연 시트로 확장

**다음 실험은 유연 시트의 서로 다른 두 모서리를 들어 지그에 올리고, 위치 오차와 파지 이탈을 별도로 재는 것이다.**

[<img src="../gallery/20261127-demo44-45-branches/assets/demo44-step000226.jpg" width="260" alt="제조 시트 실험에 참고할 시뮬레이션 선례인 옷단 후퇴 이탈 장면">](../gallery/20261127-demo44-45-branches/assets/demo44-step000226.jpg)

**발표자 메모 · 후속 설계.** 그림은 옷단이 빠진 기존 시뮬레이션 장면이다. 실물 시트에서는 먼저 지그 기준점으로 카메라–로봇 좌표 변환을 보정하고, 보정에 쓰지 않은 위치에서 오차(mm)를 잰다. 조명·반사·가림을 바꾼 시험에서는 서로 다른 두 모서리의 대응률을, 재질·마찰을 바꾼 시험에서는 들어 유지한 시간·이탈률·안착 오차(mm)를 기록한다. 강체 지그의 자세 오차는 각도(°)로 보고하고, 변형 시트의 잡을 곳은 모서리 위치와 국소 표면 방향으로 표현한다. 실물 셀의 성능과 6자유도 자세 정확도는 후속 측정 항목이다. [유연 시트 실험 및 실물 검증 설계](simulation-and-transfer.ko.md) · [현재 센서의 좌표계](../examples/teleop/contract.json)

## 한 장에 복사할 요약

> 다섯 가상 RGB-D 카메라의 관측과 양팔 명령을 20Hz로 연결하고, 기록 품질·실제 파지·최종 착의를 따로 검증했다. 선별한 6,658개 학습 전이 중 81.7%가 Studio 자료였으며, 유효한 깊이 후보 두 개가 같은 천 조각을 가리키는 사례도 확인했다. 이 결과를 바탕으로 제조용 유연 시트에서는 모서리 대응, 후퇴 중 이탈, 지그 안착 오차를 각각 측정할 계획이다.
