# PhyRC 2027 | Cooperative Robot Dressing

<p>
  <a href="#dressing-atlas-collection"><img src="docs/assets/demo44-45-branches-menu.svg" alt="Collection notes" width="18%"></a>
  <a href="docs/gallery/README.md#demo-videos"><img src="docs/assets/demonstration-videos-menu.svg" alt="Demo videos" width="16%"></a>
  <a href="docs/gallery/README.md#results-and-analysis"><img src="docs/assets/demonstration-analysis-menu.svg" alt="Results and analysis" width="21%"></a>
  <a href="docs/active/20261126-dressing-policy-research.ko.md"><img src="docs/assets/dressing-policy-research-menu.svg" alt="50-point research plan" width="23%"></a>
  <a href="docs/active/atlas-mobile.ko.md"><img src="docs/assets/mobile-observatory-menu.svg" alt="관제실" width="12%"></a>
</p>

## The challenge

- In Phase 1 of the Physical Robot Caregiving Challenge, two Stretch 4 robots dress a seated manikin in NVIDIA Isaac Sim. Both hands must emerge from separate sleeves and the head through the neckline, with the shirt facing forward.
- Cornell’s EmPRISE Lab and KAIST’s RIRO Lab organize the challenge. The real-robot phase is planned for Seoul alongside ICRA 2027. [Official challenge](https://emprise.cs.cornell.edu/phyrc/challenge-2027/)

## Official challenge demonstration

[![Official front and rear views of two Stretch 4 robots dressing the manikin, shown at 32x speed](docs/videos/Back_Front_32x.gif)](docs/videos/Back_Front_32x.mp4)

- **Organizer footage.** [Front and rear views (32×)](docs/videos/Back_Front_32x.mp4) / [Overhead video (8×)](https://emprise.cs.cornell.edu/phyrc/assets/c27/media/teleop-overhead.mp4)

[![Illustrated raw score from 0 to 50 points: pickup, sleeves, shoulder, upper arms, neckline and shirt orientation](docs/project/assets/score-roadmap-20261104/score-roadmap.en.svg)](docs/competition/EVALUATION.md)

## Research toward 50/50

![GPT-6.2 closes the control loop with camera views and robot state. The proposed learning loop uses verified recovery demonstrations and tests the policy on held-out starts.](docs/assets/dressing-research.en.svg)

- **Agentic robotics.** GPT-6.2 controls both robots from camera views and robot state. It checks whether the fabric follows the gripper before choosing the next action.
- **Learning from recoveries (planned).** Compare one correction at a time and use verified recovery segments to fine-tune π0.5 with behavior cloning.
- **Residual RL (planned).** Use reference state initialization to train residual actions from verified dressing checkpoints with a frozen base policy. Evaluate raw score and full dressing success separately from fresh randomized starts.

## Demonstrations and analysis

| Pilot 2 — Partial dressing | Pilot 45 — Wrist and grasp inspection |
| --- | --- |
| ![Demo 2: overhead and robot camera views of the first sleeve and opposite shoulder](docs/gallery/20261126-demonstrations/demonstration-2.gif) | ![Demo 45: one robot supports the shirt while the other exposes the wrist and grasps the hem](docs/gallery/20261127-demo37-45-videos/demonstration-45.gif) |

- **Pilot 2 — milestone scoring.** The local evaluator awarded 5 points each for pickup, first-sleeve passage, crossing the opposite shoulder, and left upper-arm coverage (20/50). Left upper-arm coverage was lost by the final frame. [Score events](docs/active/20261123-demonstrations.ko.md)
- **Pilot 44 — grasp retention.** Camera frames and joint logs show the hem following a roughly 30 mm gripper lift. During a neutral command, the arm retracted about 18 mm farther. The hem slipped before the command to reopen the gripper. [Grasp sequence](docs/gallery/20261127-demo44-45-branches/README.md#%EC%8B%9C%EC%97%B0-44%EC%97%90%EC%84%9C-%EC%A7%91%EA%B2%8C%EA%B0%80-%EB%8B%A4%EC%8B%9C-%EC%97%B4%EB%A6%B0-%EC%9D%B4%EC%9C%A0)
- **Pilot 45 — sleeve visibility.** With one robot supporting the shirt, the other robot’s wrist camera showed the manikin’s wrist and part of its hand. Fabric occluded the fingertips in the head-camera view, leaving sleeve passage unverified. Pilots 44 and 45 each scored 0/50 from their respective checkpoints. [Branch comparison and next trial](docs/gallery/20261127-demo44-45-branches/README.md)

## Dressing Atlas collection

Episode Studio collects independent human-operated episodes using the official Checkpoint 3 friction profile of 0.5. GPT‑6.2 Sol Ultra translates operator commands, and the operator reviews the camera views. [Episode Studio runbook (한국어)](docs/active/episode-studio.ko.md)

The archive indexes daily trials, group and checkpoint lineage, observation and action formats, and control-room and raw-data access. It includes the December 7 restoration trials and the backup coverage verified at that time. [Collection history and operations (한국어)](docs/archive/atlas-collection-history.ko.md) · [Daily archive](docs/ARCHIVE.md#chronology)

**December 3, 2026.** Collection closed with Atlas 179 and 182. The operator selected both transition-40 saved poses for reference. The left capture ended at transition 64 and the right capture ended at transition 40, with both passing capture QC. Manipulation and independent camera review used GPT‑6.2 Sol Ultra. The operator will supply the next demonstration plan after server restoration. [December 3 closeout and server handoff (한국어)](docs/active/20261203-atlas-review.ko.md)

**December 2, 2026.** G4 covers Atlas 71–78 and G5 covers Atlas 79–108 in this review. Atlas 107 and 108 closed with 240 and 212 new transitions respectively, both with full capture QC. GPT‑6.2 Sol Ultra handled manipulation and independent camera review. R0 retained the yellow fold in both runs, and R1 stayed open. The next starting point and approach await operator approval. [December 2 closeout and December 3 handoff (한국어)](docs/active/20261202-atlas-review.ko.md)

G1 preserves Pilot 1–45. G2 contains Atlas runs completed before the December 1 paired restart, including the earlier fresh and checkpoint attempts. G3 covered Atlas 33–70 and numbered each pair by round and lane. In round 001, the left lane replayed Atlas 26 from reset through transition 239 and the right lane restored its transition 203 physics slot. New actions started at local step zero. Each lane kept its verified endpoint when both advanced. If only one advanced, both inherited that endpoint. If neither advanced, both retried their respective sources. [December 1 experiment log (한국어)](docs/active/20261201-atlas-review.ko.md)

The November 30 collection closed with 23 validated fresh-start demonstrations. Twelve earned 5/50 for pickup. None earned first-sleeve passage. The review records where wrist entry failed, which grasp and transport skills remained effective on reuse, and what to test after operator review. [November 30 experiment review (한국어)](docs/active/20261130-atlas-review.ko.md)

The owner-only observatory keeps the full five-camera GIFs available when the GPU host is off. Its control-room guide links the downloadable offline gallery and the clean-server recovery instructions. [Control room](docs/active/atlas-mobile.ko.md) · [Completed demonstrations](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/)

During collection, the collector carries camera feedback into the next attempt. Its learning audit traces what reaches the next actor, which states can be restored, and whether time to pickup has improved. [Cross-episode learning audit](docs/active/atlas-rapid-review.ko.md#atlas-learning-audit)

**November 30 checkpoint.** Atlas 11 recovered bilateral support on a second starting layout at step 109. Review of the applied actions showed that some earlier grip checks accepted a jaw closure before the cloth was tested under load. The proposed comparison holds the grasp test constant and varies the length of the first transport segment. [Run evidence and proposed comparison](docs/active/atlas-rapid-review.ko.md#atlas-evidence-20261130)

**November 30, 2026 · Atlas 9–10.** Atlas 7 recovered from an initially inconclusive grasp and reached two independently verified supports at step 105. At step 140 the old timer ended the episode before a proposed regrasp could run. The next pair uses Atlas 7’s fresh-start conditions and short vertical lift. After both grips are confirmed, the left lane transports immediately. The right lane checks the opening once before transport. [Korean protocol and camera evidence](docs/active/atlas-rapid-review.ko.md#atlas-910)

<details>
<summary>Atlas 3–8 outcomes and the recovery rule for subsequent runs</summary>

All six captures passed validation; each scored 0/50. Of 14 independent contact checks, 12 were inconclusive and two confirmed retained grips. Both confirmations occurred in Atlas 7. In Atlas 5 and 7, the actor proposed a new test on the final observation, but the old stall rule closed the episode before that action was dispatched.

Beginning with Atlas 9, the recovery rule allowed time for a correction, a physical retest and a settled observation after a failed contact check, a slip, or the stall threshold. The independent reviewer, run budget and target for both wrists and elbows stayed in use. At that stage, a lane started its next fresh episode automatically after a normal finish or after exhausting recovery. Operator feedback could change its next action. [Collection procedure at the time](docs/active/atlas-rapid-review.ko.md#atlas-910)

</details>

<details>
<summary>Atlas 1–4 · earlier runs and stop conditions</summary>

The first pair closed at a safe action boundary on November 30. Both fresh resets used seed 43. Each passed full capture QC and received 5/50 for pickup, with zero sleeve points and final dressing success false. [Run evidence and experiment protocol](docs/active/atlas-rapid-review.ko.md)

| Completed run | What the cameras and decision history showed | Wall time including startup |
| --- | --- | --- |
| **Atlas 1 · 274 steps** | Three slips and 19 successive observations at one supported grasp. The cloth was eventually raised at the table. | 32m 54s · 8.33 steps/min |
| **Atlas 2 · 254 steps** | The hand and sleeve exit stayed occluded across repeated angle and lift changes. A preliminary one-wrist label subsequently disappeared. | 33m 28s · 7.59 steps/min |

| Fresh-reset run | Matched comparison at the grasp |
| --- | --- |
| **Atlas 3 · left** | Test whether the same fold follows a short lift and remains between the jaws after settling. |
| **Atlas 4 · right** | Change the proof motion to a short pull in the intended dressing direction. Check the same fold after settling. |

**Initial decision rule for Atlas 3–8.** Both runs started from verified seed 43 and use GPT-6.2-Astra Ultra, the same wrist-then-elbow target and a 320-transition budget. A separate visual reviewer sees the predeclared prediction and the public before, action-end and settled views, without the actor’s conclusion. Unverified grasps or occluded wrists do not promote the stage. Two unsuccessful probes at the same gate trigger a one-variable recovery. A third unsuccessful probe closes the run. A separate cutoff closes the run after six nonadvancing decisions, or four minutes with at least two nonadvancing decisions. Record the actual seed, last supported landmark, stop reason, review latency, official components and QC before adopting a method. [Experiment details and limitations](docs/active/atlas-rapid-review.ko.md)

**Atlas 3–4 follow-up plan.** Keep verified support while testing the other hand. Reproduce bilateral wrist and elbow coverage from three distinct verified starts before moving the collection target to the neck, both shoulders and a 50-point finish. The 3/4 pair tested the cost and reliability of a grasp check. A single pair cannot establish a success rate. [Collection and restore](docs/active/atlas-server.ko.md)

</details>

<details>
<summary>Datasets and Pilot 25 reference</summary>

| Collection | Contents |
| --- | --- |
| **PhyRC Dressing Atlas** | Fresh-start experiments with independent simulator and actor sessions per lane. Live displays, archived observations and performance data are owner-only. [Private dataset](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas) |
| **PhyRC Dressing Pilot 45** | Earlier demos 1–45 retain their original numbers and lineage. The 43 preserved recordings include 40,191 five-camera boundaries. Pilot 33–34 have plans only. Pilot 39 ends at the interruption at step 163. [Archive notes](docs/gallery/pilot45/README.ko.md) · [Full GIFs and seekable MP4s](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/#videos) |

Pilot 25 is the operator-selected reference for bilateral wrist and elbow coverage. Its local evaluator awarded 5/50 for pickup. Both sleeve exits remained unconfirmed in the historical camera review. [Pilot 25 evidence](docs/active/20261126-demo25-27-analysis.ko.md)

</details>

<a id="review-after-collection"></a>

<details>
<summary>다음 수집 방법을 결정할 때 · 기존 영상 검증과 비교 실험</summary>

1. **무엇이 반복되는지 확인한다.** 마감된 Atlas 회차를 레인·방법·실제 시드별로 모아, 같은 부위가 가려졌는지, 잡은 천이 빠졌는지, 한쪽을 조작하는 동안 반대팔이 풀렸는지 본다. 접촉 후 정체가 반복되거나 이미 성공한 동작에서 검토 대기가 길 때 아래 후보 중 하나를 고른다.
2. **기존 영상으로 판정기부터 시험한다.** “후퇴 후에도 같은 노란 접힘이 R1 턱 사이에 남는다”처럼 관찰로 검증할 예측 한 줄과 행동 전·직후·정착 후 프레임을 독립 검토기에 준다. 행동 모델의 사후 결론은 숨긴다. Pilot 44의 211–226전이는 상승 후 후퇴에서 미끄러진 사례, 45의 294전이는 손목이 보였어도 실제 소매 출구가 가려진 사례다. Pilot 26의 양 밑단 동반 상승과 Pilot 2의 공식 첫 소매 득점도 대조한다. `유지 / 이탈 / 미확인`을 기록하고 잘못된 단계 승격·놓친 미끄러짐·미확인 비율을 함께 센다. [44·45 전후 화면](docs/gallery/20261127-demo44-45-branches/README.md) · [2번 득점 기록](docs/active/20261123-demonstrations.ko.md)
3. **한 가지 수정만 비교한다.** 예를 들어 예정된 당김 방향으로 짧게 움직인 뒤, 공개 그리퍼 변위와 반대편 카메라에서 같은 천의 움직임을 확인한다. 정착 후 이탈이나 반복 가림이 관찰될 때만 GPT가 한 동작씩 복구하고 결과를 다시 본다. 공개 RGB-D와 로봇 상태를 사용하며 힘·촉각은 관측할 수 없다. 점수는 감독의 사후 평가에 둔다. 기존 방식과 후보를 같은 모델·프롬프트·전이 예산·검증된 시작 상태에서 비교한다. Pilot 슬롯에서 찾은 효과는 Atlas fresh reset과 별도 시드에서 다시 확인한다. [공개 입력과 행동 규정](docs/competition/RULES.md)
4. **채택 근거를 남긴다.** 공식 착의 항목과 최종 성공 여부, 정착 후 유지된 새 단계/GPU 시간, 사용자 검토 횟수와 모델 대기를 함께 비교한다. 원본 성공·실패 모두에 부모 실행·전이 범위·방법 버전을 남긴다. 이후 π0.5 행동 복제(BC)에는 효과를 확인한 동작과 실제 복구 구간을 우선 사용한다. [50점 정책 연구 계획](docs/active/20261126-dressing-policy-research.ko.md)

**연구 근거.** 물리적으로 시험할 수 있는 작은 기능부터 수정하는 접근은 [Goldberg의 GOFE](https://doi.org/10.1126/scirobotics.aea7390)와 [Berkeley의 모듈형 정책](https://berkeleyautomation.github.io/agentic-robotics/)을 참고한다. 실패 때만 여러 차례 복구하는 방법은 [X-Harness](https://arxiv.org/abs/2611.34778v1), 행동 설명과 물리적 달성의 구분은 [WorldLeague](https://xyangzhou.github.io/WorldLeague/), 동작 의도를 알려 주는 검토기는 [AgentRoboCritic](https://arxiv.org/abs/2611.26613)을 참고한다. [Contact Harness](https://ntumars.github.io/ContactHarness/)의 접촉 전후 확인, [Binh의 하네스 노트](https://x.com/pham_blnh/status/2126297613741744508)에서 언급한 [AMP1](https://arxiv.org/abs/2611.09892)의 깊이·보정과 호출 비용 비교, [rollout 재사용 연구](https://arxiv.org/abs/2611.33102)는 각각 검증 동작, 선택적 깊이 조회, 수집 이력 보존의 근거다.

</details>

[Research archive](docs/ARCHIVE.md) / [Challenge rules](docs/competition/RULES.md) / [Environment setup](docs/active/start.md) / [Codex setup](docs/codex-install.md)
