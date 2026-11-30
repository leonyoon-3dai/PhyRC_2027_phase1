# PhyRC 2027 | Cooperative Robot Dressing

[![Collection notes](docs/assets/demo44-45-branches-menu.svg)](#dressing-atlas-collection)
[![Demo videos](docs/assets/demonstration-videos-menu.svg)](docs/gallery/README.md#demo-videos)
[![Results and analysis](docs/assets/demonstration-analysis-menu.svg)](docs/gallery/README.md#results-and-analysis)
[![50-point research plan](docs/assets/dressing-policy-research-menu.svg)](docs/active/20261126-dressing-policy-research.ko.md)

## Dressing Atlas collection

**[Watch both runs (owner sign-in)](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/)** · [Collection PR #2](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/pull/2) · [한국어 수집 안내](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/b5a9579e496f63534893a210af79c48de2925c74/README.ko.md) · [Review future experiments](#review-after-collection)

| Collection | What the record covers |
| --- | --- |
| **Dressing Atlas** | New numbering from Atlas 1 and 2. Each lane starts from a fresh reset with its own Isaac Sim episode and GPT-6.2 Astra (Ultra) session. The first pair requested seed 43. The Nov 30, 2026 PR recorded actions from both actors and verified the initial settings and video playback. The server ledger holds each run’s evaluation after closeout. [Collection snapshot](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/b5a9579e496f63534893a210af79c48de2925c74/README.ko.md) |
| **Dressing Pilot 45** | Earlier demos 1–45 retain their original numbers and branch history. There are 43 preserved recordings with 40,191 five-camera observation boundaries. Pilot 33–34 have plans only. Pilot 39 ends at the interruption at step 163. [GitHub gallery](docs/gallery/README.md#demo-videos) · [Full GIFs and seekable MP4s (owner sign-in)](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/#videos) |

**First Atlas pair.** In Atlas 1 (left), R0 supports the shirt while R1 regrips the outer yellow hem near the left hand. In Atlas 2 (right), R1 supports the shirt while R0 aligns the sleeve opening with the right fingertips. Pilot 25 is the visual reference for bilateral coverage. Its evaluator awarded 5/50 for pickup. Both sleeve exits remained unconfirmed. [Pilot 25 evidence](docs/active/20261126-demo25-27-analysis.ko.md)

<details>
<summary>서버 Codex 인계 · 현재 수집 조건과 결과 확인</summary>

- **현재 실행 기준.** 각 레인은 접촉이 불확실할 때 2–5전이, 파지와 경로가 안정되면 12–20전이씩 진행한다. 양 손목과 양 팔꿈치를 두 카메라 이상에서 연속 두 결정 동안 확인하면 양팔 시각 목표를 기록한다. 최고 단계가 20분간 갱신되지 않고 진전 없는 결정이 4회 이상이면 해당 회차를 마감한다. 같은 레인에서 정체가 3회 연속이면 사용자 피드백을 요청한다. 실제 시드 3개에서 양팔 목표(또는 50점)와 리셋·QC·평가 유효성이 확인되면 목·어깨 단계로 넘어간다. [PR의 판정 기준](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/b5a9579e496f63534893a210af79c48de2925c74/participant/collection/atlas.py) · [다음 회차 선택](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/b5a9579e496f63534893a210af79c48de2925c74/participant/ops/dressing_atlas.py#L74-L98)
- **지금 볼 항목.** 관제실에서 좌우 레인의 마지막 관측 시각, 최근 5카메라 클립, 다음 행동, 전이/분, 모델 대기와 시뮬레이터 처리 시간을 함께 본다. 레인별 시연 번호와 실행 ID를 대조한다. [관제실 안내](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/b5a9579e496f63534893a210af79c48de2925c74/docs/active/atlas-observatory.ko.md)
- **마감 후 볼 항목.** 서버의 `output/atlas/campaign.json`에서 실행별 종료 사유(`reason`), 실제 시드(`actual_seed`), 리셋 확인(`reset_verified`), `qc`, `evaluation_valid`를 확인한다. 검증된 점수(`score`), `dressing_success`, 마지막으로 영상에서 유지된 부위를 나란히 본다. 11월 30일 PR 스냅샷에는 Atlas 마감 점수가 공개되지 않았다. [마감 필드](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/b5a9579e496f63534893a210af79c48de2925c74/participant/ops/dressing_atlas.py#L240-L268) · [서버 보존·복원 안내](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/b5a9579e496f63534893a210af79c48de2925c74/docs/active/atlas-server.ko.md)

</details>

## The challenge

- In Phase 1 of the Physical Robot Caregiving Challenge, two Stretch 4 robots dress a seated manikin in NVIDIA Isaac Sim. Both hands must emerge from separate sleeves and the head through the neckline, with the shirt facing forward.
- Cornell’s EmPRISE Lab and KAIST’s RIRO Lab organize the challenge. The real-robot phase is planned for Seoul alongside ICRA 2027. [Official challenge](https://emprise.cs.cornell.edu/phyrc/challenge-2027/)

## Official challenge demonstration

[![Official front and rear views of two Stretch 4 robots dressing the manikin, shown at 32x speed](docs/videos/Back_Front_32x.gif)](docs/videos/Back_Front_32x.mp4)

- **The task.** Two Hello Robot Stretch 4 robots dress a seated manikin in NVIDIA Isaac Sim. Each hand must emerge from a separate sleeve, with the head through the neckline and the shirt facing forward.
- **Organizer footage.** [Front and rear views (32×)](docs/videos/Back_Front_32x.mp4) / [Overhead video (8×)](https://emprise.cs.cornell.edu/phyrc/assets/c27/media/teleop-overhead.mp4)

[![Illustrated raw score from 0 to 50 points: pickup, sleeves, shoulder, upper arms, neckline and shirt orientation](docs/project/assets/score-roadmap-20261104/score-roadmap.en.svg)](docs/competition/EVALUATION.md)

## Research toward 50/50

![GPT-6.2 closes the control loop with camera views and robot state. The proposed learning loop uses verified recovery demonstrations and tests the policy on held-out starts.](docs/assets/dressing-research.en.svg)

- **Agentic robotics.** GPT-6.2 controls both robots from camera views and robot state. It checks whether the fabric follows the gripper before choosing the next action.
- **Learning from recoveries (planned).** Compare one correction at a time and use verified recovery segments to fine-tune π0.5 with behavior cloning.
- **Residual RL (planned).** Use reference state initialization to train residual actions from verified dressing checkpoints with a frozen base policy. Evaluate raw score and full dressing success separately from fresh randomized starts.

## Review after collection

The current Atlas campaign already carries visual observations into subsequent attempts and can switch methods after a plateau. Review completed Atlas runs before choosing a change to the collector. The checks below are proposals for a later comparison.

<details>
<summary>다음 수집 방법을 결정할 때 · 기존 영상 검증과 비교 실험</summary>

1. **무엇이 반복되는지 확인한다.** 마감된 Atlas 회차를 레인·방법·실제 시드별로 모아, 같은 부위가 가려졌는지, 잡은 천이 빠졌는지, 한쪽을 조작하는 동안 반대팔이 풀렸는지 본다. 접촉 후 정체가 반복되거나 이미 성공한 동작에서 검토 대기가 길 때 아래 후보 중 하나를 고른다.
2. **기존 영상으로 판정기부터 시험한다.** “후퇴 후에도 같은 노란 접힘이 R1 턱 사이에 남는다”처럼 관찰로 검증할 예측 한 줄과 행동 전·직후·정착 후 프레임을 독립 검토기에 준다. 행동 모델의 사후 결론은 숨긴다. Pilot 44의 211–226전이는 상승 후 후퇴에서 미끄러진 사례, 45의 294전이는 손목이 보였어도 실제 소매 출구가 가려진 사례다. Pilot 26의 양 밑단 동반 상승과 Pilot 2의 공식 첫 소매 득점도 대조한다. `유지 / 이탈 / 미확인`을 기록하고 잘못된 단계 승격·놓친 미끄러짐·미확인 비율을 함께 센다. [44·45 전후 화면](docs/gallery/20261127-demo44-45-branches/README.md) · [2번 득점 기록](docs/active/20261123-demonstrations.ko.md)
3. **한 가지 수정만 비교한다.** 예를 들어 예정된 당김 방향으로 짧게 움직인 뒤, 공개 그리퍼 변위와 반대편 카메라에서 같은 천의 움직임을 확인한다. 정착 후 이탈이나 반복 가림이 관찰될 때만 GPT가 한 동작씩 복구하고 결과를 다시 본다. 공개 RGB-D와 로봇 상태를 사용하며 힘·촉각은 관측할 수 없다. 점수는 감독의 사후 평가에 둔다. 기존 방식과 후보를 같은 모델·프롬프트·전이 예산·검증된 시작 상태에서 비교한다. Pilot 슬롯에서 찾은 효과는 Atlas fresh reset과 별도 시드에서 다시 확인한다. [공개 입력과 행동 규정](docs/competition/RULES.md)
4. **채택 근거를 남긴다.** 공식 착의 항목과 최종 성공 여부, 정착 후 유지된 새 단계/GPU 시간, 사용자 검토 횟수와 모델 대기를 함께 비교한다. 원본 성공·실패 모두에 부모 실행·전이 범위·방법 버전을 남긴다. 이후 π0.5 행동 복제(BC)에는 효과를 확인한 동작과 실제 복구 구간을 우선 사용한다. [50점 정책 연구 계획](docs/active/20261126-dressing-policy-research.ko.md)

**연구 근거.** 물리적으로 시험할 수 있는 작은 기능부터 수정하는 접근은 [Goldberg의 GOFE](https://doi.org/10.1126/scirobotics.aea7390)와 [Berkeley의 모듈형 정책](https://berkeleyautomation.github.io/agentic-robotics/)을 참고한다. 실패 때만 여러 차례 복구하는 방법은 [X-Harness](https://arxiv.org/abs/2611.34778v1), 행동 설명과 물리적 달성의 구분은 [WorldLeague](https://xyangzhou.github.io/WorldLeague/), 동작 의도를 알려 주는 검토기는 [AgentRoboCritic](https://arxiv.org/abs/2611.26613)을 참고한다. [Contact Harness](https://ntumars.github.io/ContactHarness/)의 접촉 전후 확인, [Binh의 하네스 노트](https://x.com/pham_blnh/status/2126297613741744508)에서 언급한 [AMP1](https://arxiv.org/abs/2611.09892)의 깊이·보정과 호출 비용 비교, [rollout 재사용 연구](https://arxiv.org/abs/2611.33102)는 각각 검증 동작, 선택적 깊이 조회, 수집 이력 보존의 근거다.

</details>

## Demonstrations and analysis

| Pilot 2 — Partial dressing | Pilot 45 — Wrist and grasp inspection |
| --- | --- |
| ![Demo 2: overhead and robot camera views of the first sleeve and opposite shoulder](docs/gallery/20261126-demonstrations/demonstration-2.gif) | ![Demo 45: one robot supports the shirt while the other exposes the wrist and grasps the hem](docs/gallery/20261127-demo37-45-videos/demonstration-45.gif) |

- **Pilot 2 — milestone scoring.** The local evaluator awarded 5 points each for pickup, first-sleeve passage, crossing the opposite shoulder, and left upper-arm coverage (20/50). Left upper-arm coverage was lost by the final frame. [Score events](docs/active/20261123-demonstrations.ko.md)
- **Pilot 44 — grasp retention.** Camera frames and joint logs show the hem following a roughly 30 mm gripper lift. During a neutral command, the arm retracted about 18 mm farther. The hem slipped before the command to reopen the gripper. [Grasp sequence](docs/gallery/20261127-demo44-45-branches/README.md#%EC%8B%9C%EC%97%B0-44%EC%97%90%EC%84%9C-%EC%A7%91%EA%B2%8C%EA%B0%80-%EB%8B%A4%EC%8B%9C-%EC%97%B4%EB%A6%B0-%EC%9D%B4%EC%9C%A0)
- **Pilot 45 — sleeve visibility.** With one robot supporting the shirt, the other robot’s wrist camera showed the manikin’s wrist and part of its hand. Fabric occluded the fingertips in the head-camera view, leaving sleeve passage unverified. Pilots 44 and 45 each scored 0/50 from their respective checkpoints. [Branch comparison and next trial](docs/gallery/20261127-demo44-45-branches/README.md)

[Research archive](docs/ARCHIVE.md) / [Challenge rules](docs/competition/RULES.md) / [Environment setup](docs/active/start.md) / [Codex setup](docs/codex-install.md)
