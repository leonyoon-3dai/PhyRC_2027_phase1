# CP3 득점 실험 기록

[실험 기준](score-first.ko.md) · [12월 13일 분기 기준](review-1213.ko.md#strategy)

개발 진단과 제출 전 검증을 구분한다. 기존 A/B 원장을 바꾸지 않는다. 시각은 한국시간이며, 시간과 메모리는 별도 표기가 없으면 L40 한 장을 사용하는 호스트에서 측정한다. 실행 명령은 복원한 원본과 분리한 `cp3-score` 작업 트리 기준이다.

## 12월 13일 복원과 확인

- 23:47에 12월 10일 인계본 48,635,152,304바이트, 88개 객체, 147개 파일의 검증과 복원을 마쳤다. 첫 복원 프로세스가 중단되어 동일 요청을 다시 실행했다. 이미 받은 객체의 크기와 SHA-256, 멤버 해시도 다시 확인했다. 개발 독립 판독은 6건, 정식 A·B는 각각 0건이다.
- 23:54에 CP3 `2d949c3a`, 무작위 시작, 셔츠와 마네킹 마찰 0.5, 이미지 3개의 ID, 두 A 번들의 SHA-256을 대조했다. [π0.5 9,600단계](media/A-pi05-training.json)와 [SmolVLA 1,600단계](media/A-smol-training.json)를 그대로 쓴다. 복원 환경의 사전 검사에서 누락 항목은 없었다.
- Astra 6.3 Ultra는 격리한 CLI 0.166.0에서 거절됐다. 같은 격리 조건의 0.177.4에서 T3 공개 관측 3개로 호출과 재개 두 번에 성공했다. 호출별 21.46초, 33.88초, 15.50초다. 응답 이벤트에 모델명이 없어서 응답별 CLI 사용량 기록의 모델명과 세션 일치 여부를 확인했다. 서버의 별도 증명은 없다. 도구 호출과 로봇 행동 전송은 0건이다. 예시 및 18207/155 시작 행동 해시가 기존 6.2 시행과 일치했다. 이 검사는 T3 성공 여부를 측정하지 않는다.

## 새 배치에서 비교할 후보

| 실험 | ZIP SHA-256 | 달라진 조건 |
|---|---|---|
| geometry-93e98f0 | `16cb9e57d435a8656232b28445a57de2c9349dce4d89571a23b45f8c571db7f5` | 공개 머리·손목 RGB-D와 로봇 상태로 옷단 양끝을 찾고, 짧게 들어 천이 따라오는지 확인한다. |
| direct-v1 | `2d4c2033af25a326650148bf1eea20e719a3637ab8cbe2c045b2d8bb3675ea7c` | 위 픽업 후 개요 카메라와 로봇 기둥의 상대 위치로 추정한 손을 향해 옷을 운반한다. |
| hybrid-v1 | `08581b0d4148e299af82bbb8680a5cdfbe47ee8e946e79601089e3f79de633d8` | direct-v1의 손 정렬·당기기·하강 각 구간에서 첫 16행동만 SmolVLA A에 맡긴다. 이동 속도를 제한하고 파지 의도를 유지한다. |

세 후보는 시드·고정 테이블·시작 행동·평가 점수·내부 물체 좌표를 입력으로 받지 않는다. 카메라 보정에는 공개 로봇 USD와 정책 계약의 고정 광학 파라미터를 사용했다. [A 선별 시연](selection.json)의 훈련용 Atlas 18·26 공개 RGB-D에서 초기 옷단과 손 위치 추정을 확인했다. 과거 마찰 0.35의 두 시연은 같은 출발 배치에 가깝다. 위치 추정의 일관성과 이상적인 관절 응답의 CPU 점검 결과만으로는 CP3 파지나 착의 여부를 판단할 수 없다.

### 실행 경로

`D=/data/phyrc-score/candidates`, `PY=/home/shadeform/PhyRC_2027_phase1/.venv/bin/python`으로 둔다. 이미 생성된 ZIP이나 실행을 덮어쓰지 않는다. 제출 전 평가는 해시가 고정된 후보 하나를 선택한 뒤에만 진행한다.

```bash
"$PY" -m participant.score_first.pilot --candidate "$D/geometry-93e98f0" --steps 600
# 다음 두 명령은 새 호스트에서 후보를 생성할 때 쓴다.
"$PY" -m participant.score_first.package "$D/direct-v1.zip"
"$PY" -m participant.score_first.package "$D/hybrid-v1.zip" --smol
# CHECK는 아직 없는 새 폴더의 절대 경로, ZIP은 검토한 후보의 절대 경로다.
"$PY" -m participant.score_first.check_zip smoke --zip "$ZIP" --check "$CHECK"
"$PY" -m participant.score_first.check_zip dev --check "$CHECK"
"$PY" -m participant.score_first.check_zip validation --check "$CHECK"
```

기술 오류가 생기면 실행별 로그와 시작 시각을 보존한다. 개발 시드 42의 짧은 진단은 900초 평가와 별개다. 보류 시드 80131·92821은 후보 고정 후에만 사용한다. Codabench 제출은 보류한다.

12월 14일 00:07에 ZIP을 해제한 direct-v1과 hybrid-v1의 CPU 동작을 확인했다. 두 후보 모두 공개 관측의 초기화와 첫 행동을 두 번 확인했다. hybrid-v1은 CPU로 별도 실행한 SmolVLA에 훈련 시연의 공개 관측을 제공하고 정렬 단계의 첫 명령을 두 번 검사했다. NNPACK 미지원 경고가 있었고 추론은 완료했다. 이는 제어권 인계 단위 검사다. 새 시작부터 정렬 단계까지 스스로 도달하는지, GPU 공식 평가를 완주하는지는 별도로 확인해야 한다.
