# 발표용 실제 관측 자료

[Data Pipeline](README.md) / [발표 구성과 그림](presentation.ko.md)

두 그림은 **1920×1080, 16:9 PNG**다. 첫 장에서는 양팔 행동 한 건을 카메라 기록과 맞추고, 두 번째 장에서는 기술 검증을 통과한 시연에서 교정할 동작을 찾는다. 각 그림 아래의 PNG를 내려받아 슬라이드 한 장에 넣을 수 있다.

## 1. 다섯 카메라 관측과 양팔 행동을 연결하기

[![관측 572의 가상 RGB-D 다섯 시야와 0.05초 동안 실제로 기록한 양팔 행동](assets/rgbd-action-sample.png)](assets/rgbd-action-sample.png)

**캡션** · 원격조작 시뮬레이션 영상 28.60초에 해당하는 관측 572다. 전체·머리·손목의 다섯 RGB 화면과 전체 카메라의 깊이 미리보기를 한 장에 배치했다. 초록색 ‘정책 입력’은 초기 실험의 두 VLA에 공급하는 RGB 세 장을 표시한다. 이 장면의 조작자는 사람이다. [발표용 PNG 다운로드](https://raw.githubusercontent.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/data-pipeline/assets/rgbd-action-sample.png) · [카메라별 입력 규격](../initial-experiment/plan.ko.md)

**권장 발화** · “영상에서 옷이 보인 시각을 행동 표에서 찾아보겠습니다. 이때 R1은 뒤로 움직이면서 팔을 수축하라는 명령을 받았습니다. 다음 관측까지 0.05초, 물리틱으로는 12틱입니다. 이렇게 움직이기 직전의 화면과 실제 실행 명령을 연결해 학습 표본을 만듭니다.”

| 확인할 항목 | 확인한 원본 |
|---|---|
| 영상과 시계 | 미리보기 143번 프레임은 영상 28.6초, 관측 572, 시뮬레이터 시계 28.6083348초, 물리틱 6,864에 대응한다. [프레임 색인](../examples/teleop/video_frame_index.csv) |
| 카메라 | 좌우 반전 없이 공개 합성 이미지에서 각 카메라의 원래 256×256 영역을 잘라 다시 배치했다. 화면의 깊이는 시각화된 회색조다. [RGB 원본](../examples/teleop/preview_rgb.png) · [깊이 원본](../examples/teleop/preview_depth.png) |
| 양팔 행동 | 행동 표본 572의 R1 전진축과 팔 신장축은 각각 −1이고 나머지 16개 명령은 0이다. 정규화된 명령값이다. 다음 관측은 28.6583348초, 물리틱 6,876이다. [실행 명령 CSV](../examples/teleop/demo_0_actions.csv) · [직전 관측](../examples/teleop/demo_0_obs.csv) · [다음 관측](../examples/teleop/demo_0_next_obs.csv) |
| 기록 품질 | 전체 시연의 1,142개 전이에 대해 공개 상태·행동 일치, 다섯 RGB-D 카메라와 관측 연속성을 검사했다. [검증 결과](../examples/teleop/validation.json) · [시연 설명](../examples/teleop/README.md) |

**RGB 영상** · 재생 막대를 28.60초로 옮기면 그림에 사용한 다섯 시야를 함께 볼 수 있다.

https://github.com/user-attachments/assets/d4b147dd-b7cc-4727-ac8a-ff262a135398

**깊이 영상** · 같은 시각에 어떤 표면이 가까웠는지 회색조로 확인한다.

https://github.com/user-attachments/assets/40c1452b-8927-4c20-a9e3-b3cd1014096f

짧은 GIF는 16–28초 구간을 소개한다. [RGB MP4](../videos/sample_all_cameras_rgb.mp4) · [깊이 MP4](../videos/sample_all_cameras_depth.mp4) · [RGB GIF](../videos/sample_cameras_rgb.gif) · [깊이 GIF](../videos/sample_cameras_depth.gif)

### 픽셀에서 3차원 좌표로

가상 카메라는 같은 물리 시각에 RGB, 광축 방향의 깊이 Z(미터), 유효 마스크를 기록한다. 픽셀 좌표와 깊이 배열을 같은 카메라·같은 시각에서 맞추고, 원래 해상도의 내부행렬 K를 사용하면 카메라 기준 좌표는 `P = Z K⁻¹ [u, v, 1]ᵀ`가 된다. 카메라의 X는 오른쪽, Y는 아래쪽, Z는 앞쪽이다. 작업장 좌표가 필요하면 해당 시각의 카메라 외부변환도 적용해야 한다. [센서 구현](../../src/PhyRC_Sim/Policy/sensors.py) · [좌표계 규격](../examples/teleop/contract.json)

**별도 검증** · 공개 E06 기록의 두 시점에서 다섯 카메라의 중심 픽셀을 검사했다. 10표본 중 8개에서 광축 깊이를 읽었고, 유효 마스크가 꺼진 R1 손목 2개는 XYZ를 비워 뒀다. 아래 주석 그림은 옷 색으로 고른 픽셀을 원본 영상에서 확인하는 다른 예다. 제조용 부품 위치 연구로 옮길 때에는 실제 카메라와 작업대의 보정, 독립 기준물 대비 위치·자세 오차를 추가로 측정해야 한다. 여기서 검증한 범위는 시뮬레이터에서의 좌표 변환이며, 실물 스테레오·LiDAR 캘리브레이션과 물체 6자유도 정답 자세는 미측정이다. [역투영 검증](../collection/experiments/2026-11-06-b1-depth-sanity.ko.md) · [수치·해시](../collection/assets/20261106-b1-depth-sanity/result.json) · [실제 RGB](../collection/assets/20261106-b1b-color-depth-roi/obs00002-robot_0_head.png) · [후보 픽셀 주석](../collection/assets/20261106-b1b-color-depth-roi/obs00002-robot_0_head-annotation.svg)

## 2. 옷단이 빠진 시점과 집게가 열린 시점

[![시연 44의 211·226·232·400번째 경계에서 옷단이 이탈하고 재파지되는 과정, 기술 검증 400/400과 최종 0/50점](assets/grasp-release-review.png)](assets/grasp-release-review.png)

**캡션** · 시연 44의 R0 머리·손목 카메라로 반대편 R1의 조작을 본 화면이다. 10.55초에는 노란 밑단이 R1과 함께 올라왔다. 11.30초에는 닫힘 명령이 유지되는 동안 밑단이 턱 아래로 빠져 보였고, 11.30–11.60초에 재파지를 위한 열림 명령이 이어졌다. 종료 20.00초에는 다시 든 밑단이 보인다. [발표용 PNG 다운로드](https://raw.githubusercontent.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/data-pipeline/assets/grasp-release-review.png) · [전이별 명령·화면·품질 검토](../gallery/20261127-demo44-45-branches/README.md)

**권장 발화** · “집게를 열어서 옷을 놓쳤을까요? 영상을 멈춰 보면 후퇴 중 옷단이 먼저 빠졌고, 여는 명령은 그 뒤에 나옵니다. 400개 전이가 모두 기록 검사를 통과했지만 이 시연의 최종 점수는 0점입니다. 그래서 후퇴할 때 옷단을 유지하는 동작을 다음 수집의 교정 후보로 남깁니다.”

**판독 근거** · 네 열은 같은 실행의 211·226·232·400번째 경계다. 카메라 픽셀과 전이 순서는 실제 공개 기록에서 가져왔다. 오른쪽의 ‘교정 후보’는 이 기록을 바탕으로 제안한 후속 수집 항목이다. 이 사례의 B 학습 채택과 팔꿈치 착의 달성은 확인되지 않았다. [211](../gallery/20261127-demo44-45-branches/assets/demo44-step000211.jpg) · [226](../gallery/20261127-demo44-45-branches/assets/demo44-step000226.jpg) · [232](../gallery/20261127-demo44-45-branches/assets/demo44-step000232.jpg) · [400](../gallery/20261127-demo44-45-branches/assets/demo44-step000400.jpg) · [원본 프레임 해시](../gallery/20261127-demo44-45-branches/assets/frames.json)

**시연 44 영상** · 11.30초 전후를 비교하면 옷단 이탈과 집게 열림 순서를 볼 수 있다.

https://github.com/user-attachments/assets/f1c303ae-62cf-479d-bc20-b7fd36b54d5e

1배속 MP4에는 20Hz로 시작 경계와 마지막 경계를 포함한 401프레임이 있다. [시연 44 MP4](../gallery/assets/20261127-demo44-full/event.mp4) · [시연 44 GIF](../gallery/20261127-demo37-45-videos/demonstration-44.gif) · [영상 출처와 해시](../gallery/20261127-demo37-45-videos/provenance.json)

## 슬라이드에서 재사용하기

PPT에는 PNG 또는 위의 공개 MP4를 삽입하고, 발표자 노트에 시연명·관측 번호 또는 전이 번호와 이 페이지 링크를 남긴다. 그림에서 덧붙인 부분은 카메라 명칭·시각·측정값·설명 문구다. 소스 이미지는 카메라 경계에서 잘라 표시 크기만 조절했다. 수치를 재확인할 때도 위 공개 CSV·JSON·영상만으로 같은 행과 프레임을 찾을 수 있다.
