# 셔츠를 들어 올린 뒤, 손목은 어디로 갔을까?

[프로젝트 홈](../../../README.md)　/　[실험 이력](../README.md)　/　**12월 14일 CP3 영상 분석**

<a id="follow"></a>

**[▶ V6와 V8 동시 재생](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#follow)**　·　[후퇴와 재진입 비교](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#retry)　·　[개발 실험 18건 전체](#all)　·　[버전별 실패 분석](../from-demos-to-submission.ko.md#next-trial)

[![배치 18207의 V6와 V8. 45초에 오른손이 보이는 위치와 파란 옷감의 차이](../media/v6-v8-45s.png)](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#follow)

**V6와 V8 · 41~46초**　위는 V6, 아래는 V8이다. V6에서는 오른손이 보인다. V8은 오른쪽을 더 당기고 반대쪽을 맞췄지만 두 손목이 가려졌다. 두 실행 모두 픽업 5점, 첫 소매 0점이다. [움직이는 비교 영상과 동작 기록](../from-demos-to-submission.ko.md#v8)

**V7 · 48초 전후**　V7은 한 번 물러났다가 재진입했다. [정지 화면과 이동 거리](../from-demos-to-submission.ko.md#v6-v7)에서 V6와 비교할 수 있다.

**v3는 세 개발 배치에서 모두 셔츠를 들어 올려 5/50점을 얻었다. 첫 소매 득점은 없었다.** 먼저 아래 세 영상의 줄무늬 팔과 파란 소매 끝을 비교해 보자. v5에서는 한쪽 손목이 소매 입구 옆으로 빗나간다.

[![45~60초 R1 머리 카메라. 왼쪽부터 v3 동시 당기기, v4 당긴 뒤 이동, v5 정렬부터 이동](media/sleeve-loop.webp)](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#triple)

**[▶ 영상 두 개를 나란히 재생](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#sleeves)**　·　[세 버전 동시 재생](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#triple)　·　[18건 영상 목록](#all)　·　[실험별 측정값](records.json) · [오프라인 저장](#offline)

본문의 움직이는 그림은 **2배속**, 아래에 적은 시각은 시뮬레이션 기준이다. 위의 V6·V8 사진을 누르면 두 영상이 함께 열린다. [45초 사진 원본](../media/v6-v8-45s.png) 비교 화면은 GitHub에 저장된 파일을 **raw.githack.com**으로 연다. 안내가 뜨면 **Open the page**를 누른다. 계정이나 로그인은 필요 없다.

| 보고 싶은 차이 | 비교 화면에서 볼 곳 |
|---|---|
| [손목이 빗나간 순간](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#shift) | **50~60초** · R1 머리와 손목에서 줄무늬 팔이 파란 소매 안으로 향하는지 본다. |
| [운반 중 전도](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#route) | **38~42초** · 전체 카메라에서 두 로봇 사이 간격이 좁아지는 순간을 본다. |
| [회전 보정의 효과](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#turn) | **41~46초** · 집게가 회전하면서 노란 옷단이 안으로 접히는지 비교한다. |
| [다른 배치에서 같은 정책](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#batches) | **26~40초** · 26385의 베이스가 기울었다가 회복되는 과정을 본다. |

비교 화면에서 **← →**로 0.2초씩 이동하고 **스페이스**로 재생·정지한다. 반복을 켜고 시간 막대를 옮기면 그 지점부터 반복한다. 각 영상의 **확대**로 손목을 자세히 볼 수 있다.

## 1　첫 소매 0점의 세 가지 장면

[![v3, v4, v5의 R1 머리와 양쪽 손목을 50초, 55초, 60초에 비교한 사진](media/sleeves.jpg)](media/sleeves.jpg)

| 시드 42 | 바꾼 동작 | 독립 영상 판독 |
|---|---|---|
| [v3](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v3-42) | 두 집게의 간격을 유지하며 양쪽을 함께 당겼다. | 55~60초에 손목이 가려 **확인 불가** |
| [v4](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v4-42) | 당긴 뒤 셔츠를 R0 쪽으로 옮기며 R1 쪽을 더 깊게 당겼다. | 55초에 한 손이 천 가장자리에 보인다. 소매 진입은 **확인 불가** |
| [v5](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v5-42) | 옆으로 옮기는 시점을 손 정렬 단계로 앞당겼다. | 한쪽 손목이 소매 입구 옆으로 뻗어 **양쪽 진입 실패**. 반대쪽은 천에 가렸다. |

**첫 소매 5점의 조건**은 한 손의 손목과 손끝이 모두 해당 소매 끝으로 빠져나오는 것이다. 독립 판독은 두 손목이 각각 다른 소매에 들어갔는지를 확인한다. 영상에서 가린 장면은 `unknown`으로 두었다. [공식 채점 기준](../../competition/EVALUATION.md#score-items)

## 2　세 배치 모두 옷단 양끝을 잡았나?

[![RGB-D 픽업 실험의 14~28초. 양쪽 머리와 R1 손목 카메라로 보는 옷단 부착과 상승](media/grasp-loop.webp)](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#pickup)

**시드 42 · 픽업만 시험한 실행, 14~28초.** 20초 무렵 노란 가장자리 양끝이 집게에 물리고 천이 함께 올라온다. 23.25초에 픽업 5점을 얻었다.

[![v3의 서로 다른 세 배치에서 옷단 접근, 왼쪽과 오른쪽의 시험 리프트, 운반 비교](media/pickup.jpg)](media/pickup.jpg)

| v3 개발 배치 | 픽업 득점 시각 | 두 집게 동시 지지 | 양쪽 동시 상승 | 첫 소매 | 합계 |
|---|---:|---:|---:|---:|---:|
| [42](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v3-42) | 23.25초 | 40.50초 | 39.75초 | 0 | **5/50** |
| [18207](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v3-18207) | 14.90초 | 48.85초 | 48.10초 | 0 | **5/50** |
| [26385](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v3-26385) | 14.90초 | 48.85초 | 48.10초 | 0 | **5/50** |

세 실행 모두 같은 로컬 정책을 사용했고, 미리 기록한 행동 없이 처음부터 60초씩 진행했다. 평균은 **5/50점**이다. 26385에서는 손 앞으로 이동하는 도중 29.55초에 R0가 **13.25°**까지 기울었고 손 정렬을 시작할 때는 0.23°로 돌아왔다. 세 개발 배치로 대회 비공개 배치의 성공률을 추정할 수는 없다.

## 3　마네킹 앞에서 넘어지던 로봇은 어떻게 달라졌나?

[![35~46초 전체 화면. v1 전도와 v2, v3의 운반 성공 장면 비교](media/carry-loop.webp)](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#route)

[![v1은 40.40초에 기울기 45도를 넘고 v2와 v3는 회전 중 집게 간격이 달라진다](media/turn.jpg)](media/turn.jpg)

- **v1 → v2**　추정한 손 중심을 기준으로 옆으로 운반하는 경로를 44cm 앞으로 옮겼다. 시드 42에서 전도가 사라졌고 두 집게로 들어 올린 최장 시간은 20.10초에서 39.70초로 늘었다.
- **v2 → v3**　베이스가 돌 때 집게 끝이 안쪽으로 움직이는 양을 보정했다. 회전 중 집게의 최소 수평 간격은 **19.79cm → 44.42cm**로 늘었다. 집게 간격만으로는 천의 두 겹이 벌어져 손이 들어갈 공간이 생겼는지 알 수 없다.

## 4　다른 모델이 맡은 구간

### SmolVLA · 손 정렬부터 개입

[![시드 42의 R0 머리 카메라에서 v2와 SmolVLA 결합을 비교한 영상](media/smol-loop.webp)](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#vla)

**47~60초.** 기하 제어가 옷을 운반하고 SmolVLA가 정렬·당기기·하강 초반에 각각 16개 행동을 제안했다. 두 실행 모두 5점이고 손목은 천에 가렸다. 정책 추론 합계는 0.827초에서 7.935초로 늘었다.

### Astra 6.3 · 한쪽을 잡은 채 뒤집기

[![Astra 6.3이 한쪽 집게로 옷을 지지하고 돌리는 T3 영상](media/astra-loop.webp)](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#flip)

**42~60초.** 18207의 검증된 양쪽 파지 자세까지 155개 행동을 재생한 뒤 시작한 T3 진단이다. 한쪽으로 돌리는 동작은 보이지만 V넥이 아래를 향했는지는 불분명했다. **부분 달성**으로 기록했고 새 배치 성적에서 제외했다. [이전 Astra 6.2 실험](../review-1213.ko.md)

### π0.5 A · 테이블 접근

[![π0.5의 시드 42 접근 진단. 전체, R0 머리와 손목 영상에 보이는 접근 실패](media/t1-loop.webp)](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#grip)

**20~36초.** 접근 지시를 준 T1 진단에서 목표 테이블에 도달하지 못했다. R0의 기울기가 31.50초에 45°를 넘었다. 집게 부착과 득점은 모두 0이었다.

<a id="all"></a>

## 5　전체 영상과 소요 시간

제목을 누르면 비교 화면에서 해당 영상의 핵심 구간이 열린다. 시간 막대를 맨 왼쪽으로 옮기면 처음부터 볼 수 있다. MP4는 공개 카메라 5대의 5 Hz 기록을 15 fps로 묶은 3배속 파일이다. 촬영 시각은 화면에 표시된다.

| 실행 | 배치 | 구간 | 점수 | 실제 소요 | 파일 |
|---|---:|---:|---:|---:|---|
| [π0.5 A · T1 접근](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#pi05) | 42 | 60초 | 0 | 24분 00초 | [MP4](media/pi05.mp4) |
| [RGB-D · 픽업](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#pickup) | 42 | 30초 | 5 | 10분 13초 | [MP4](media/pickup.mp4) |
| [v1 · 운반](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v1) | 42 | 60초 | 5 | 20분 26초 | [MP4](media/v1.mp4) |
| [v2 · 경로 조정](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v2) | 42 | 60초 | 5 | 21분 42초 | [MP4](media/v2.mp4) |
| [v2 + SmolVLA](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#hybrid) | 42 | 60초 | 5 | 21분 56초 | [MP4](media/hybrid.mp4) |
| [Astra 6.3 · T3 분리 진단](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#astra63) | 18207 | 60초 | 5 | 65분 40초 | [MP4](media/astra63.mp4) |
| [v3 · 회전 보정](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v3-42) | 42 | 60초 | 5 | 21분 06초 | [MP4](media/v3-42.mp4) |
| [v4 · 당긴 뒤 이동](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v4-42) | 42 | 60초 | 5 | 21분 06초 | [MP4](media/v4-42.mp4) |
| [v5 · 정렬부터 이동](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v5-42) | 42 | 60초 | 5 | 21분 20초 | [MP4](media/v5-42.mp4) |
| [v3 · 두 번째 배치](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v3-18207) | 18207 | 60초 | 5 | 23분 24초 | [MP4](media/v3-18207.mp4) |
| [v3 · 세 번째 배치](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v3-26385) | 26385 | 60초 | 5 | 23분 09초 | [MP4](media/v3-26385.mp4) |
| [v4 · 당긴 뒤 이동](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v4-18207) | 18207 | 60초 | 5 | 24분 46초 | [MP4](media/v4-18207.mp4) |
| [v5 · 정렬부터 이동](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v5-18207) | 18207 | 60초 | 5 | 23분 49초 | [MP4](media/v5-18207.mp4) |
| [v4 · 당긴 뒤 이동](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v4-26385) | 26385 | 60초 | 5 | 23분 32초 | [MP4](media/v4-26385.mp4) |
| [v5 · 정렬부터 이동](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v5-26385) | 26385 | 60초 | 5 | 20분 44초 | [MP4](media/v5-26385.mp4) |
| [v6 · 중앙 당김](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v6-18207) | 18207 | 60초 | 5 | 23분 22초 | [MP4](media/v6-18207.mp4) |
| [v7 · 재진입](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v7-18207) | 18207 | 60초 | 5 | 23분 38초 | [MP4](media/v7-18207.mp4) |
| [v8 · 오른쪽 추가 당김](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#v8-18207) | 18207 | 60초 | 5 | 24분 41초 | [MP4](media/v8-18207.mp4) |

배치 26385의 v5는 양쪽 파지를 유지했지만 정렬을 마치지 못했다. 이 실행에서 영상 판독의 통과는 파지 기준에 해당한다. [같은 배치의 v4와 비교](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/8a30cc574835aa1cb416200054971c6ed0b878d9/docs/initial-experiment/cp3-dec14/index.html#carry)

[같은 시각에 맞춘 v3·v4·v5 비교 영상 MP4](media/compare.mp4) · [독립 판독문과 결과·영상 SHA-256](records.json) · [시간순 실험 기록](../score-first-log.ko.md) · [기존 6건의 개발 영상](../README.md#새-실험-결과)

**기록 범위**　2026년 12월 14일 10:16 KST까지 판독한 CP3 개발 진단 18건. L40 한 장에서 마찰 0.5로 실행했다. 로봇 상태는 20 Hz로 측정했다. 표의 시간은 시작부터 종료까지의 실행 시간이며 별도 영상 판독 시간은 제외했다. 모든 실행에서 최종 착의 성공은 `false`였다. 보류 배치 검증과 Codabench 제출은 포함하지 않는다.

<a id="offline"></a>

## 서버를 끈 뒤에도 비교하기

저장소를 내려받은 PC에서 이 폴더의 `index.html`을 브라우저로 열면 된다. `media` 폴더를 같은 위치에 둔다. 영상 18건과 세 버전 비교 영상, 포스터를 HTML 파일 하나로 묶으려면 저장소 루트에서 아래 명령을 실행한다. [생성기](offline.py)는 Python 표준 라이브러리로 파일 해시를 확인하고, 지정한 이름의 파일이 이미 있으면 중단한다.

```bash
python3 docs/initial-experiment/cp3-dec14/offline.py PhyRC-CP3-V8.html
```

완성된 `PhyRC-CP3-V8.html`만 복사해 브라우저에서 열면 인터넷 연결이나 GPU 없이 재생할 수 있다. 외부 GitHub 문서로 이동할 때는 인터넷이 필요하다.
