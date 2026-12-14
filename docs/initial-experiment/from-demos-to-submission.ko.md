<a id="top"></a>

# V1–V8 · 시연에서 로컬 정책까지

[최신 시연](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html) · [V9 계획](v9.ko.md) · [개발 실험 18건](cp3-dec14/README.md#all) · [실행 원장](score-first-log.ko.md) · [상세 분석 원문](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/e7f759a2160ca6fbf4cb3d0f1b1b73f05a1a6774/docs/initial-experiment/from-demos-to-submission.ko.md)

<a id="next-trial"></a>

## 다음 실험 · V9

- **기준 사례**　V6 33–37초에 노란 밑단 두 줄이 함께 손목 위를 지나감
- **확인 순서**　밑단 개방 → 손끝 → 첫 손목 → 반대 손목 → 양쪽 동시 유지
- **제어**　각 손의 진입·가림·이탈을 구분하고 확인한 단계부터 재시도
- **재개**　[클린 서버 준비](score-first.ko.md) · [V9.01 실행 전 구현](score-first.ko.md#first-run) · [영상 등록](v9.ko.md#publish)

<a id="motion"></a>
<a id="next"></a>

## RGB-D 직접 제어

| 버전 | 변경한 동작 | 결과 |
|---|---|---|
| [V1](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html#v1) | 양쪽 파지 후 운반 | 회전 중 R0 기울기 45° 초과 |
| [V2](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html#v2) | 운반 경로 조정 | 전도 방지. 집게 간격 최소 19.8cm |
| [V3](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html#v3-18207) | 회전 중 집게 간격 보정 | 세 개발 배치 모두 픽업 5점 |
| [V4](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html#v4-18207) · [V5](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html#v5-18207) | 옆으로 이동하는 시점 변경 | 여섯 시행 모두 첫 소매 0점 |
| [V6](#v6-v7) · [V7](#v6-v7) | 중앙 당김, 후퇴 후 재진입 | V6 손목 진입 실패. V7 가림 |
| [V8](#v8) | 오른쪽 추가 당김 후 왼쪽 정렬 | 가림. 픽업 5점, 첫 소매 0점 |

<details>
<summary>V4 · 접근부터 당김까지 12단계 영상</summary>

![배치 18207의 v4. 접근, 양쪽 파지, 운반, 정렬, 당기기까지 12단계가 표시된 전체·R1·R0 공개 카메라 영상](media/v4-18207-motion.webp)

[손 위치 추정](../../participant/score_first/hands.py) · [파지](../../participant/score_first/policy.py) · [운반과 당김](../../participant/score_first/transfer.py)

</details>

<a id="v6-v7"></a>

### V6 · V7

- [V6](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html#v6-18207)　33–37초에 두 줄 모두 손 위로 이동. 45초의 손 노출은 진입 증거에서 제외
- [V7](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html#v7-18207)　후퇴 후 재진입. 양손 가림, 49.15초 이후 중립 유지
- [비교 영상](media/v6-v7-18207.webp) · [원본 판독과 해시](media/refine-18207.json)

<a id="v8"></a>

### V8

- [V8](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html#v8-18207)　41.95–45.40초 오른쪽 두 번 당김 → 46.15초까지 왼쪽 정렬
- 양손 가림. 마지막 13.85초 동안 중립 명령 유지
- [V6·V8 비교 영상](media/v6-v8-18207.webp) · [측정값](media/follow-18207.json) · [원장](score-first-log.ko.md#v8)

<a id="history"></a>

## 모방학습과 직접 조작

- [BC‑001](../first-submission/results.ko.md#seed-42)　사람의 시연 5건 학습, 1건 검증. 로컬 900초 평가 0/50점
- [73초 실험](../table-pickup-pilot/README.md)　CNN 두 종류·π0.5·SmolVLA 모두 파지 실패
- [조건 A](selection.json)　10개 시연에서 6,658전이 선별. 양쪽 손목 안착이 검증된 구간 0건
- [학습·평가](training.ko.md)　A 학습 완료. 교정 시연 추가 전후의 정식 A/B 비교 보류

<a id="astra"></a>

### GPT‑6.3 Astra

- [T3 영상](https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/main/docs/initial-experiment/cp3-dec14/latest.html#astra63)　양쪽 파지 후 시작. 한쪽 지지로 회전했으나 V넥 방향 미확인
- [실험 기록](score-first-log.ko.md)　60초 동안 172회 응답. V3–V8은 로컬 20 Hz 직접 제어
- [V9 계획](v9.ko.md#roadmap)　개발 전략·복구 검토와 독립 판독을 분리

<a id="submit"></a>

## 제출 후보 검증

- **픽업**　같은 집게로 5cm 이상 들어 3초 유지
- **소매**　손목과 손끝이 모두 소매 밖으로 나와야 득점
- **최종 성공**　두 손이 서로 다른 소매 밖에 있고 머리·목 통과와 앞면 정렬을 동시에 0.5초 유지
- **제출물**　로컬 `policy.py`와 필요한 모듈·가중치. 외부 GPT·네트워크·평가 정보 입력 제외
- **순서**　후보 ZIP 고정 → 로드 검사 → 900초 개발 평가 → 보류 배치 검증
- **현재**　[BC‑001 접수본](../first-submission/results.ko.md#codabench-1095281) 유지. 별도 요청 시에만 업로드

[공식 채점](../competition/EVALUATION.md#score-items) · [정책 규격](../competition/POLICY.md#preparing-a-submission) · [후보 검증 명령](score-first.ko.md#candidate) · [홈](../../README.md)
