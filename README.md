# PhyRC 2027 | Cooperative Robot Dressing

[![Collection notes](docs/assets/demo44-45-branches-menu.svg)](docs/gallery/20261127-demo44-45-branches/README.md)
[![Demo videos](docs/assets/demonstration-videos-menu.svg)](docs/gallery/README.md#demo-videos)
[![Results and analysis](docs/assets/demonstration-analysis-menu.svg)](docs/gallery/README.md#results-and-analysis)
[![50-point research plan](docs/assets/dressing-policy-research-menu.svg)](docs/active/20261126-dressing-policy-research.ko.md)

## Official challenge demonstration

[![Official front and rear views of two Stretch 4 robots dressing the manikin, shown at 32x speed](docs/videos/Back_Front_32x.gif)](docs/videos/Back_Front_32x.mp4)

- **The task.** Two Hello Robot Stretch 4 robots dress a seated manikin in NVIDIA Isaac Sim. Each hand must emerge from a separate sleeve, with the head through the neckline and the shirt facing forward.
- **Organizer footage.** [Front and rear views (32×)](docs/videos/Back_Front_32x.mp4) / [Overhead video (8×)](https://emprise.cs.cornell.edu/phyrc/assets/c27/media/teleop-overhead.mp4) / [Official challenge](https://emprise.cs.cornell.edu/phyrc/challenge-2027/)

[![Raw scoring: six 5-point milestones for pickup, sleeves, shoulder and upper arms; 10 points each for the head through the neckline and correct shirt orientation](docs/assets/dressing-score.en.svg)](docs/competition/EVALUATION.md)

## Research toward 50/50

![Implemented GPT-6.2 control loop and proposed policy-learning loop using verified recovery demonstrations](docs/assets/dressing-research.en.svg)

- **Agentic robotics.** GPT-6.2 controls both robots from camera views and robot state. It checks whether the fabric follows the gripper before choosing the next action.
- **Recursive self-improvement (planned).** Replay failed attempts, test one correction at a time, and use verified recoveries to fine-tune π0.5 with behavior cloning.
- **Residual RL (planned).** Use reference state initialization to train residual actions from verified dressing checkpoints with a frozen base policy. Evaluate raw score and full dressing success separately from fresh randomized starts.

## Demonstrations and analysis

| Demo 2 — Partial dressing | Demo 45 — Wrist and grasp inspection |
| --- | --- |
| ![Demo 2: overhead and robot camera views of the first sleeve and opposite shoulder](docs/gallery/20261126-demonstrations/demonstration-2.gif) | ![Demo 45: one robot supports the shirt while the other exposes the wrist and grasps the hem](docs/gallery/20261127-demo37-45-videos/demonstration-45.gif) |

- **Demo 2 — 20/50 locally.** The autonomous run earned points for shirt pickup, first sleeve passage, opposite shoulder coverage, and left upper-arm coverage. [Score breakdown](docs/active/20261123-demonstrations.ko.md)
- **Demos 44 and 45 — 0/50 on each local restart.** Demo 44 recovered a slipping grasp. Demo 45 exposed the wrist and part of the hand. Sleeve passage remains unverified in both runs. [Frame-by-frame comparison and next collection plan](docs/gallery/20261127-demo44-45-branches/README.md)

[Research archive](docs/ARCHIVE.md) / [Challenge rules](docs/competition/RULES.md) / [Environment setup](docs/active/start.md) / [Codex setup](docs/codex-install.md)
