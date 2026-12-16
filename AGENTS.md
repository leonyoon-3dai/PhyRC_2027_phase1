# Codex · PhyRC 2027 작업 지침

## GPT 사용 설정 · 2026-12-14부터 새 GPT 버전 출시 전까지

- 새 GPT 호출은 모두 `gpt-6.3-astra`와 추론 강도 `ultra`만 사용. Codex, 하위 에이전트, 분석·코딩·영상 판독, 행동 생성, 교정 시연 수집과 검증에 동일하게 적용
- 미지원·사용량 제한·설정 불일치 시 다른 모델이나 낮은 강도로 전환하지 않음. 새 버전 출시 시 적용 버전과 호환성을 다시 확인
- 새 시연의 모델·강도·CLI 버전·응답별 사용 기록을 검증. 기존 모델의 기록은 실제 출처 그대로 보존. V8 복원 전용 트리에서 새 GPT 호출 금지
- 2026-12-16 기존 서버는 왼손 밑단 정리와 오른손 재파지 연습을 마치고 두 영상을 공개했다. 사용자가 두 영상을 확인해 후속 방법을 정할 때까지 이 서버의 새 실행만 보류한다. 독립 판독·원본 백업·복원 검증은 계속한다.
- 2026-12-16 신규 서버 [A는 다음 착의 단계, B는 처음부터의 정책 검증](docs/initial-experiment/v9.ko.md#next46)을 병행한다. A는 R85 다음 R82·R80의 서로 다른 양손 자세를 각각 복원한다. B는 S02 다음부터 개발 18207 초기화 시연만 실행한다. 0초부터의 소매 득점과 복원 연습 결과를 구분한다. 추가 제출은 사용자 결정 전까지 보류한다.
- 2026-12-16 기존 서버의 [손목 중앙 윗겹 지지](docs/initial-experiment/v9.ko.md#center42)는 후속 검토안이다. 목표 쪽 로봇이 손목 쪽을 맡고 반대 로봇이 두 손목 사이 파란 윗겹을 받친다. A는 왼손, B는 오른손이다. 진행 중인 [밑단 정리 A](docs/initial-experiment/v9.ko.md#hem41)와 [오른쪽 소매 B](docs/initial-experiment/v9.ko.md#right40)는 기존 코드와 기록을 유지한다. 새 연습은 정체가 지속되면 30초 또는 45초에 로컬 진단을 마치고 다음 미실행 조건을 선택한다.
- 2026-12-16 기존 서버의 [양쪽 집게 해제 후 소매 재파지](docs/initial-experiment/v9.ko.md#free39) 기록을 보존한다. 두 환경 모두 두 집게를 함께 놓고 새 위치에서 다시 잡는다. A는 착용자의 왼손, B는 오른손에 집중한다. 첫 소매 5점을 공식 채점기의 로컬 진단에서 우선 확인한다. 0초부터 시작하는 V9.30은 보류한다. 사용자가 일반 모드로 전환한 뒤 시작하는 직접 제어 시연은 GPT‑6.3 Astra Ultra의 [기본 속도](docs/initial-experiment/v9.ko.md#standard38)를 사용한다. 첫 호출과 재개 호출 모두 Fast 요청을 생략하고 `requested_service_tier=standard`와 소요 시간을 확인한다. 이미 시작한 시연은 시작 당시의 코드와 기록으로 검증한다.
- [설치·실행](docs/codex-install.md) · [교정 시연 검증](docs/initial-experiment/training.ko.md)

## 현재 작업 · V9 양쪽 손목 안착과 같은 시연의 V10 팔꿈치 접근

**[클린 서버 재개](docs/initial-experiment/score-first.ko.md) → [V9 동작·판정](docs/initial-experiment/v9.ko.md) → [실행 원장](docs/initial-experiment/score-first-log.ko.md#v9)**

- 2026-12-16 17시 02분 KST에 [S02 접수 1115746](docs/initial-experiment/score-first-log.ko.md#codabench-1115746)을 확인했다. 채점 중이던 S01은 Codabench에서 S02로 대체되어 취소됐다. 후속 제출 전 현재 후보의 채점 완료와 결과 기록 여부를 확인한다. 아직 채점 중이라면 교체 시 취소될 수 있음을 사용자에게 먼저 알린다. 추가 제출은 별도 사용자 결정에 따른다.
- 2026-12-16 16시 이후 [신규 A만 연속 착의](docs/initial-experiment/v9.ko.md#advance50)로 변경했다. R87을 마치고 R70 왼손 21초 자세에서 오른손 진입부터 시도한다. 새 양손 시험과 0.5초 동시 지지 확인 후 그 환경에서 팔꿈치와 한쪽 소매까지 이어간다. 기존 A·B 및 신규 B의 예약은 유지한다. 추가 제출은 별도 사용자 결정 전까지 하지 않는다.
- 2026-12-16 오후 [두 서버의 네 정책 시연](docs/initial-experiment/v9.ko.md#quad47)을 승인했다. 기존 A·B의 GPT 직접 제어는 종료했다. 두 서버 모두 공개 RGB-D와 MLP v3 자동정책을 쓴다. 신규 A는 R85, B는 0초부터 150초인 S02를 마치고 단계 연습으로 전환한다. 한 시연의 종료나 판독이 다른 시연의 시작을 막지 않게 한다. 같은 저장점과 같은 정책 조합은 반복하지 않는다.
- 18시 KST까지 사용자가 [정책 갤러리](docs/initial-experiment/cp3-dec14/policy.html)를 보며 후보를 판단한다. 복원 연습의 추가 소매 점수와 초기화 실행 결과를 분리한다. S01·S02의 제출물과 접수 기록은 보존하고 추가 제출은 사용자 결정 후에만 한다.
- 2026-12-16 정책 서버 [R83부터](docs/initial-experiment/v9.ko.md#quick44) 양손 이동 시험 뒤 가림이 이어지면 시점을 바꾸고 뒤처진 팔만 3~5mm씩 시험한다. 연속 0.5초 지지 기준과 CP3 채점은 유지한다. 기존 R77·82의 종료 검증 뒤 각 환경을 넘겨받는다.
- 두 서버의 네 시연은 기존 서버의 `init.sh` 옆 `progress.txt`에 5분마다 한국 시각으로 요약한다. S01 개선 가능성과 근거, 미검증 단계를 구분해 기록한다. 조회 실패나 오래된 기록은 현재값으로 추정하지 않는다.
- 2026-12-16 [S01 예비 제출 1115451](docs/initial-experiment/score-first-log.ko.md#codabench-1115451)은 접수와 파일 대조, 형식 검사를 마쳤다. 재제출하지 않는다. 정책 서버는 R75·76의 다음 조건인 R79·80부터 팔꿈치 연습을 재개했다. 별도 요청 없이 교체 제출을 진행하지 않는다.
- 2026-12-16 R79·80을 마친 뒤 남은 정책 서버의 팔꿈치 접근 연습에는 [공식 채점기 로컬 진단](docs/initial-experiment/v9.ko.md#policy-sleeve-score)을 연결한다. 복원 직후의 점수와 이후 새로 받은 소매 점수를 분리한다. 기존 R79·80은 소급 채점하지 않는다.
- 2026-12-16 정책 서버 [R75부터](docs/initial-experiment/v9.ko.md#carry75) R70의 RGB-D + MLP v3로 팔꿈치 접근을 검증한다. A는 R12에서 시야 재확인, B는 R70의 왼손 지지 자세에서 재검사와 짧은 전진을 시도한다. 두 환경 모두 후보 저장과 양손 동시 지지, 소매 득점을 구분한다.
- 2026-12-16 정책 서버 [R67~R74 두 모델 비교](docs/initial-experiment/v9.ko.md#twin67)는 양쪽 모두 배치 18207의 R12 44.20초에서 시작한다. 왼손 연습 저장점과 양손 지지, 공식 소매 점수를 구분한다.
- 2026-12-15 기준 V9.26 18207에서 95.65초에 두 손목 지지 확인 후 V10을 54.35초 진행했다. V9.27은 왼손 진입 미확인. 42 재현과 18207의 손목 자세 재구성, 같은 저장점의 B·A 연습을 마쳤다. 26385 재현과 A 연습의 첫 후속 시연은 각각 개선 B안이다. 실행 원장과 최신 목록에서 미실행 조건 확인
- 과거 GPT 직접 제어 시연에 한해 [V9.17부터](docs/initial-experiment/v9.ko.md#operator) GPT‑6.3 Astra Ultra가 0초부터 두 로봇의 모든 명령을 선택. 이전 파지·운반·회전 동작 자동 실행 금지. 기존 경험과 관측을 제공하고 전 구간 명령 일치를 검증
- 추가 피드백 전까지 현재 서버의 [독립 두 시연을 병렬 실행](docs/initial-experiment/v9.ko.md#parallel). 기존 작업부터 추적. 부하·GPT 응답·완료 시각으로 처리량을 비교하고 문제가 없고 이득이 조금이라도 있으면 계속 병렬로 진행. 매 종료마다 영상·판정·자원 사용량·복원 검증을 기록하고 GPT가 다음 조건을 정해 이어감
- 새 서버의 [R14–17 비교](docs/initial-experiment/v9.ko.md#wrist-v2)는 0초부터 90초와 손목 직전 복원 후 60초로 고정한다. 연습 상위 두 후보를 두 번째 저장점에서 확인한다. 본시연 점수와 연습 성과를 분리하고 모델이 실제로 바꾼 명령을 확인한다.
- V6 33–37초에 노란 밑단 두 줄 모두 손목 위로 이동. 진입 실패 사례로 사용
- V8 5/50점, 첫 소매 0점, 양손 가림. 밑단 안착과 소매 득점은 별개
- 사용자가 **실험 재개**를 요청하면 아래 순서로 진행. 문서·복원·검토만 요청한 경우 해당 범위만 수행

## 재개 순서

1. KST 시각, 실행 중인 프로세스·컨테이너, Git 작업 트리, 마지막 실행 ID 확인. 중복 실행 금지
2. [V8 고정 백업 복원](docs/initial-experiment/score-first.ko.md#restore) 전 최신 코드용 작업 트리 분리. 복원본 변경은 커밋하지 않음
3. [복원 검증](docs/initial-experiment/score-first.ko.md#verify) 후 `/home/shadeform/phyrc-score`에서 개발. 완료한 단계는 검증 후 건너뛰기
4. [첫 실행 전 구현](docs/initial-experiment/score-first.ko.md#first-run)과 CPU 검사. 새 후보는 18207에서, 성공 후 같은 후보의 재현은 42와 26385에서 0초부터 후보와 같은 길이로 실행. V9.07–20은 90초, [V9.21–25](docs/initial-experiment/v9.ko.md#extended)는 120초, [V9.26·27](docs/initial-experiment/v9.ko.md#pair150)은 150초. 밑단 개방과 첫 손목 진입을 한 시연 안에서 시도
5. 매 시연 종료 시 [최신 영상 등록](docs/initial-experiment/v9.ko.md#publish). 실패도 기록. 독립 판독과 RGB-D 측정을 종합해 다음 조건을 스스로 선택. [판단 근거](docs/initial-experiment/v9.ko.md#decision) 기록 후 사용자 피드백 대기 없이 진행
6. 밑단 개방 → 첫 손목 → 첫 손목 유지하며 반대쪽 진입 → 양쪽 동시 안착 0.5초. 불명·이탈 시 재확인
7. 각 시연에서 두 손목 지지 확인 즉시 같은 환경에서 V10으로 이어감. 18207 성공 후 같은 후보를 42·26385에서 병렬로 재현. [후속 단계](docs/initial-experiment/v9.ko.md#roadmap)는 손목 검증 결과에 맞춰 진행

- 두 공식 트리의 실행 기록과 최신 목록에서 후보·배치 중복 확인. 트리별 잠금·출력·격리 세션 분리. 게시 순서와 목록 병합은 한 곳에서 관리. 실행 중인 후보의 제어 소스와 모델 지침은 고정

## 손목 지지 이후 병렬 운영

- 사용자가 승인한 [손목 재구성과 V10](docs/initial-experiment/v9.ko.md#history)을 시작하면 한 환경은 18207에서 연습하고, 다른 환경은 성공한 V9 후보의 42·26385 재현을 순서대로 수행한다. 원래 후보의 코드와 제어 지침은 실행 당시 버전으로 고정한다.
- 18207 손목 연습은 [한쪽 소매를 먼저 찾는 B](docs/initial-experiment/v9.ko.md#cuff-first)부터 실행한다. 통과한 같은 저장점을 다시 검증해 A와 비교한다. 개발 연습과 0초부터의 재현을 구분한다.
- 저장점에서 시작한 시연은 개발용이다. 두 손목 시험과 동시 지지를 다시 확인한다. 12월 16일부터 기존 서버의 팔꿈치 접근 후 소매 연습은 공식 CP3 채점기를 로컬 진단에 사용한다. 연습 시작 뒤 새로 얻은 소매 점수만 별도로 기록한다. 제어기와 영상 판독에는 채점 정보를 전달하지 않는다. 연장과 전환 기준은 [소매 연습](docs/initial-experiment/v9.ko.md#exit60)을 따른다. 복원 결과는 제출 점수에서 제외한다.

## 병행하는 정책 개발

- 12월 16일 R28 이후 신규 서버에서 [R29 손목 진입 재현](docs/initial-experiment/v9.ko.md#entry29)을 우선한다. R12와 R13의 서로 다른 자세에서 동일한 RGB-D + MLP로 병렬 연습한다. 지지와 팔꿈치 접근이 재현되면 각각 검증된 자세를 다음 연습에 사용한다.
- [MLP v3와 후속 운영](docs/initial-experiment/v9.ko.md#learn31)에서 기존 서버 두 시연과 신규 서버 두 시연을 각각 독립적으로 이어간다. 종료 원인을 기록하고 다음 조건을 선택한다. 사용자 응답이나 다른 시연의 종료를 기다리지 않는다. 같은 조건의 중복 실행은 제외한다.
- 사용자가 개별 승인한 S01과 S02 이후의 후보에는 기존 기준을 적용한다. 기존 서버에서 한 시연의 공식 CP3 원점수 10점 이상을 얻고 이후 별도 실험에서 재확인할 때까지 신규 서버 정책의 0초 최종 검증을 보류한다. 복원 진단과 정책 검증을 구분한다. 0초 정책도 전체 10점 이상일 때만 사용자에게 제출 후보로 제시한다. 사용자 최종 결정 전 Codabench 업로드 금지.

- 이번 병렬 연습에는 두 서버 모두 외부 호출 없이 동작하는 정책을 사용한다. GPT는 실험 설계와 종료 후 독립 영상 판독에 사용한다. 두 서버의 후보 해시·배치·실행 ID로 중복을 확인한다. Codabench 접수는 별도 요청 때만 한다.
- V9 개발 29건의 공개 RGB-D와 행동을 검증한 뒤 개발 원본으로 보존한다. 사용자가 승인한 별도 학습 실험에서만 18207의 검수된 손목 결정을 사용한다. [배치 구분과 검증](docs/initial-experiment/v9.ko.md#offline-candidate)

## 실행 범위

- 과거 A/B 60회 대기열, `clean_host launch`, 이전 예약 게시, V6–V8 `refine`, BC‑001 재학습, Atlas 수집은 V9 시작 절차에서 제외
- [기존 BC‑001](docs/first-submission/results.ko.md#codabench-1095281)과 V8 후보·결과·판독 원본 보존
- 보류 배치 80131·92821은 후보 고정 후 검증 전용. **S02 이후 교체 제출은 별도 요청 시에만 진행**

## 관측과 판정

- [공식 규칙](docs/competition/RULES.md) · [행동 규격](config/policy_interface.json) · [점수](docs/competition/EVALUATION.md)
- 조작기·판독기 입력은 공개 카메라 5대와 허용 관측만 사용. 점수·평가 파일·audit·seed·자유 시점·내부 기하는 분리
- 화면 왼쪽 R1, 오른쪽 R0. 위 head, 아래 wrist. 원본 행동 순서는 R0, R1
- `float32 (2,9)` · 정책 20 Hz · 제어 60 Hz · 물리 240 Hz · CP3 마찰 0.5
- 단계 판정, 점수, `success`, 기술 QC, 학습 채택 여부 분리. 가림은 보류
- 기존 학습 실험 `wrist-18207-v1`은 V9.17–25의 18207로 유지한다. [R11 별도 실험](docs/initial-experiment/v9.ko.md#policy-trajectory)은 사용자가 승인한 V9.25·26의 18207 손목 구간에서 추출한 상대 자세를 쓴다. 42·26385와 보류 시행은 학습에서 제외한다. 동일 원본의 분기와 인접 구간은 같은 분할 유지

## GitHub와 백업

- 검증한 코드·테스트·문서·공개 시연 영상만 선별. 커밋마다 `origin`에 fast-forward 푸시하고 원격 반영 확인
- Git 인증이 없으면 연결된 GitHub 도구 사용. 자동 푸시 설정은 [bootstrap.sh](participant/ops/bootstrap.sh) 참고
- 시행별 실행 ID·후보 해시·로그·판독·점수·실행 환경 기록. GPU 실측과 CPU 검사를 구분
- 에피소드 원본·운영 DB·`.runtime/`·인증 파일·비밀 키 공개 금지. 종료 원본은 비공개 Hugging Face에 백업 후 [복원 검증](docs/initial-experiment/score-first.ko.md#handoff)
- 기존 실행·백업을 덮어쓰지 않음. 서버 종료는 사용자가 직접 진행

## 과거 작업을 따로 요청받은 경우

- [사람 주도 Episode Studio](docs/active/episode-studio.ko.md) · CP3 0.5 · 에피소드별 전이 0부터
- [Atlas 350회 마감](docs/archive/atlas-collection-history.ko.md) · [과거 복원](docs/active/atlas-recovery-20261204.md) · [Pilot 45](docs/gallery/pilot45/README.ko.md)
- 이전 0.35 수집 명령은 해당 시점 재현 전용. 한 환경에는 제어원 하나만 유지
- [이전 작업별 상세 지침](https://github.com/leonyoon-3dai/PhyRC_2027_phase1/blob/e7f759a2160ca6fbf4cb3d0f1b1b73f05a1a6774/AGENTS.md#L18) · [보관 목차](docs/ARCHIVE.md)
