# PhyRC 2027 | Cooperative Robot Dressing

<p>
  <a href="#dressing-atlas-collection"><img src="docs/assets/demo44-45-branches-menu.svg" alt="Collection notes" width="18%"></a>
  <a href="docs/gallery/README.md#demo-videos"><img src="docs/assets/demonstration-videos-menu.svg" alt="Demo videos" width="16%"></a>
  <a href="docs/gallery/README.md#results-and-analysis"><img src="docs/assets/demonstration-analysis-menu.svg" alt="Results and analysis" width="21%"></a>
  <a href="docs/first-submission/research.ko.md"><img src="docs/assets/dressing-policy-research-menu.svg" alt="50-point research plan" width="23%"></a>
  <a href="#atlas-control-room"><img src="docs/assets/mobile-observatory-menu.svg" alt="관제실" width="12%"></a>
</p>

## 73-second table pickup pilot

Watch two Stretch robots try to find the T-shirt, grasp it, and lift it together. The seed-42 report compares the submitted baseline, a CNN trained on selected demonstrations, π0.5 and SmolVLA. It includes training examples, rollout footage and L40S performance measurements.

[![Open the pilot report in Korean](docs/assets/table-pickup-report.svg)](docs/table-pickup-pilot/README.md)

## First submission

**[연구계획서 PDF · 테이블 파지에서 양팔 소매 통과까지 (한국어 슬라이드)](docs/first-submission/dressing-policy-research.ko.pdf)**

The proposal compares the trained baseline, stage-verified demonstrations from multiple friction conditions, and bimanual policies trained with reviewed corrections.

**[Review the baseline and run it on a clean GPU host](docs/first-submission/README.md)** · [Data by operator and control method](docs/first-submission/data.ko.md) · [Pinned split](docs/first-submission/studio.json) · [Training and release code](participant/first_submission/) · [Research after the first score](docs/first-submission/research.ko.md)

Six independent Episode Studio demonstrations at checkpoint 3 friction **0.5** contain **27,633 transitions**. The first behavior cloning run uses five episodes for training and holds out one complete episode for model selection. The operator reported fabric near both shoulders. No demonstration confirms a 50-point dressing.

The L40S baseline completed 40 epochs. Epoch 3 had the lowest validation weighted MSE (0.10094, compared with 0.14533 for a neutral policy). A 900-second local evaluation on seed 42 completed with 0/50 points. [Local evaluation and submission status](docs/first-submission/results.ko.md)

## The challenge

- In Phase 1 of the Physical Robot Caregiving Challenge, two Stretch 4 robots dress a seated manikin in NVIDIA Isaac Sim. Both hands must emerge from separate sleeves and the head through the neckline, with the shirt facing forward.
- Cornell’s EmPRISE Lab and KAIST’s RIRO Lab organize the challenge. The real-robot phase is planned for Seoul alongside ICRA 2027. [Official challenge](https://emprise.cs.cornell.edu/phyrc/challenge-2027/)

## Official challenge demonstration

[![Official front and rear views of two Stretch 4 robots dressing the manikin, shown at 32x speed](docs/videos/Back_Front_32x.gif)](docs/videos/Back_Front_32x.mp4)

- **Organizer footage.** [Front and rear views (32×)](docs/videos/Back_Front_32x.mp4) / [Overhead video (8×)](https://emprise.cs.cornell.edu/phyrc/assets/c27/media/teleop-overhead.mp4)

[![Illustrated raw score from 0 to 50 points: pickup, sleeves, shoulder, upper arms, neckline and shirt orientation](docs/project/assets/score-roadmap-20261104/score-roadmap.en.svg)](docs/competition/EVALUATION.md)

## Research toward 50/50

![GPT-6.2 closes the control loop with camera views and robot state. The proposed learning loop uses verified recovery demonstrations and tests the policy on held-out starts.](docs/assets/dressing-research.en.svg)

- **First policy.** A shared camera encoder combines five RGB views with measured robot state. It predicts eight paired actions and executes two before observing again. The submission runs offline.
- **Recovery data.** Compare public camera views and robot motion to identify where a grasp slipped, a sleeve came off or the neckline stopped moving. Test short corrections at these states after the first submission.
- **Residual RL and reference state initialization.** Train small corrections to the frozen baseline from verified intermediate states. Compare policies from fresh randomized resets and track raw points and full dressing success separately.

## Demonstrations and analysis

| Pilot 2 — Partial dressing | Pilot 45 — Wrist and grasp inspection |
| --- | --- |
| ![Demo 2: overhead and robot camera views of the first sleeve and opposite shoulder](docs/gallery/20261126-demonstrations/demonstration-2.gif) | ![Demo 45: one robot supports the shirt while the other exposes the wrist and grasps the hem](docs/gallery/20261127-demo37-45-videos/demonstration-45.gif) |

- **Pilot 2 — milestone scoring.** The local evaluator awarded 5 points each for pickup, first-sleeve passage, crossing the opposite shoulder, and left upper-arm coverage (20/50). Left upper-arm coverage was lost by the final frame. [Score events](docs/active/20261123-demonstrations.ko.md)
- **Pilot 44 — grasp retention.** Camera frames and joint logs show the hem following a roughly 30 mm gripper lift. During a neutral command, the arm retracted about 18 mm farther. The hem slipped before the command to reopen the gripper. [Grasp sequence](docs/gallery/20261127-demo44-45-branches/README.md#%EC%8B%9C%EC%97%B0-44%EC%97%90%EC%84%9C-%EC%A7%91%EA%B2%8C%EA%B0%80-%EB%8B%A4%EC%8B%9C-%EC%97%B4%EB%A6%B0-%EC%9D%B4%EC%9C%A0)
- **Pilot 45 — sleeve visibility.** With one robot supporting the shirt, the other robot’s wrist camera showed the manikin’s wrist and part of its hand. Fabric occluded the fingertips in the head-camera view, leaving sleeve passage unverified. Pilots 44 and 45 each scored 0/50 from their respective checkpoints. [Branch comparison and next trial](docs/gallery/20261127-demo44-45-branches/README.md)

## Dressing Atlas collection

The Atlas archive records **350 closed runs and 292 captures that passed QC** at the end of paired collection. The subsequent Episode Studio collection includes one chat-directed episode and five button-operated episodes at checkpoint 3 friction **0.5**. The operator reviews the five camera views and uses direction buttons with numeric speed and duration inputs. [Atlas final closeout](docs/archive/atlas-collection-history.ko.md#2026년-12월-7일-복원-후-시연)

<a id="atlas-control-room"></a>

| Open | What you’ll find |
| --- | --- |
| [Control room and videos](docs/active/atlas-mobile.ko.md) | Episode Studio, the owner-only Atlas five-camera gallery, Pilot 45 and the offline video archive. |
| [Data by collection method](docs/first-submission/data.ko.md) · [Evidence index](docs/first-submission/history.json) | Keyboard, Astra and Sol control, human corrections, independent reviews, replay prefixes, slots and button commands. |
| [Experiments by date](docs/ARCHIVE.md#chronology) | Daily results from early human trials through the final Atlas closeout, with links to videos and evidence. |
| [Groups, lanes and checkpoints](docs/archive/atlas-collection-history.ko.md#시연-그룹과-출발-계보) | E-series and G1–G5, run IDs, parent runs, replay ranges and restored start points. |
| [What changed after failed trials](docs/archive/atlas-collection-history.ko.md#atlas-lessons) | Grasp retention, occluded wrists, recovery timing and why later motions were stopped or held. |
| [Collector runbook](docs/active/episode-studio.ko.md) · [Atlas server recovery](docs/active/atlas-mobile.ko.md#atlas-restore) | Current Episode Studio operations, Atlas restart baselines and clean-server recovery. |
| [Raw data on Hugging Face](docs/archive/atlas-collection-history.ko.md#atlas-raw-data) | Verified Atlas and E/Pilot revisions, run lookup and the Episode Studio data layout. |

<a id="review-after-collection"></a>

[Experiment comparison method](docs/active/atlas-rapid-review.ko.md#review-after-collection) · [Research archive](docs/ARCHIVE.md) · [Challenge rules](docs/competition/RULES.md) · [Environment setup](docs/active/start.md) · [Codex setup](docs/codex-install.md)
