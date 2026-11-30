# PhyRC 2027 | Cooperative Robot Dressing

[Collection notes](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/#notes) · [Demo videos](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/#videos) · [Results and analysis](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/#results)

**[Open the live two-demo dashboard →](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/)** · [한국어 수집 안내](README.ko.md)

| Collection | Contents |
| --- | --- |
| **PhyRC Dressing Pilot 45** | Historical experiments 1–45, branch lineage, local evaluations and camera evidence. All 43 preserved recordings have full-duration, five-camera GIF and seekable MP4 exports. Demos 33 and 34 have plans only. [Archive and research notes](docs/gallery/pilot45/README.ko.md) · [Demo 25 full GIF](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/pilot45/?demo=25&format=gif#videos) |
| **PhyRC Dressing Atlas** | Fresh-start collection with independent left and right GPT-6.2-Astra Ultra actors. Numbering begins at 1 and 2. The first target is repeated bilateral wrist and elbow coverage comparable to Pilot 25. The next target is both shoulders, neckline passage and the 50-point dressing score. [Private dataset](https://huggingface.co/datasets/leonayoon/phyrc-dressing-atlas) · [Clean-server restore](docs/active/atlas-server.ko.md) · [Dashboard operations](docs/active/atlas-observatory.ko.md) |

The dashboard shows both current five-camera observations, recent review clips, elapsed wall time, transitions/minute, recent model and simulator latency, and GPU utilization. Each lane retains its plan, next action, stop condition and recent visual observations. The two initial policies test supporting the hem while regrasping its outer fold, and supporting one side while aligning the other hand with its sleeve opening. **Pilot 25** is the operator-selected visual reference. Its local evaluator awarded 5/50 for pickup. [Detailed evidence](docs/active/20261126-demo25-27-analysis.ko.md)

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
- **Recursive self-improvement (planned).** Replay failed attempts, test one correction at a time, and use verified recoveries to fine-tune π0.5 with behavior cloning.
- **Residual RL (planned).** Use reference state initialization to train residual actions from verified dressing checkpoints with a frozen base policy. Evaluate raw score and full dressing success separately from fresh randomized starts.

## Demonstrations and analysis

| Demo 2 — Partial dressing | Demo 45 — Wrist and grasp inspection |
| --- | --- |
| ![Demo 2: overhead and robot camera views of the first sleeve and opposite shoulder](docs/gallery/20261126-demonstrations/demonstration-2.gif) | ![Demo 45: one robot supports the shirt while the other exposes the wrist and grasps the hem](docs/gallery/20261127-demo37-45-videos/demonstration-45.gif) |

- **Demo 2 — milestone scoring.** The local evaluator awarded 5 points each for pickup, first-sleeve passage, crossing the opposite shoulder, and left upper-arm coverage (20/50). Left upper-arm coverage was lost by the final frame. [Score events](docs/active/20261123-demonstrations.ko.md)
- **Demo 44 — grasp retention.** Camera frames and joint logs show the hem following a roughly 30 mm gripper lift. During a neutral command, the arm retracted about 18 mm farther. The hem slipped before the command to reopen the gripper. [Grasp sequence](docs/gallery/20261127-demo44-45-branches/README.md#%EC%8B%9C%EC%97%B0-44%EC%97%90%EC%84%9C-%EC%A7%91%EA%B2%8C%EA%B0%80-%EB%8B%A4%EC%8B%9C-%EC%97%B4%EB%A6%B0-%EC%9D%B4%EC%9C%A0)
- **Demo 45 — sleeve visibility.** With one robot supporting the shirt, the other robot’s wrist camera showed the manikin’s wrist and part of its hand. Fabric occluded the fingertips in the head-camera view, leaving sleeve passage unverified. Demos 44 and 45 each scored 0/50 from their respective checkpoints. [Branch comparison and next trial](docs/gallery/20261127-demo44-45-branches/README.md)

[Research archive](docs/ARCHIVE.md) / [Challenge rules](docs/competition/RULES.md) / [Environment setup](docs/active/start.md) / [Codex setup](docs/codex-install.md)
