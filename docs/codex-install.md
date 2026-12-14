# 클린 서버에서 V9 시작

[홈](../README.md) · [복원 명령](initial-experiment/score-first.ko.md#restore) · [V9 계획](initial-experiment/v9.ko.md)

## 1. Codex CLI 설치

- Ubuntu · Bash · `sudo` · Git
- **[Node.js 20과 npm 설치 명령 한 번에 복사](codex-install-npm.md)**
- 설치된 서버에서는 `codex --version` 확인

## 2. 로그인

```bash
codex login --device-auth
codex login status
```

- 터미널의 주소와 일회용 코드로 본인 인증
- 비공개 백업용 Hugging Face 로그인은 [복원 단계](initial-experiment/score-first.ko.md#restore)에서 별도 진행

## 3. main 복제

빈 서버에서 한 번만 실행. 복원 스크립트가 아래 경로와 HTTPS 원격 주소를 검사합니다.

```bash
git clone --branch main https://github.com/leonyoon-3dai/PhyRC_2027_phase1.git /home/shadeform/PhyRC_2027_phase1
```

## 4. Codex 실행

```bash
cd /home/shadeform/PhyRC_2027_phase1
codex --no-alt-screen -m gpt-6.3-astra -c 'model_reasoning_effort="ultra"'
```

새 GPT 버전 출시 전까지 모든 작업에 같은 설정을 사용한다. 계속 쓸 서버에서는 `~/.codex/config.toml`의 최상위 네 항목을 아래 값으로 지정한다. 기존 로그인·프로젝트 설정은 유지한다.

```toml
model = "gpt-6.3-astra"
model_reasoning_effort = "ultra"
plan_mode_reasoning_effort = "ultra"
review_model = "gpt-6.3-astra"
```

## 5. Codex에 붙여넣기

```text
https://github.com/leonyoon-3dai/PhyRC_2027_phase1
AGENTS.md와 docs/initial-experiment/score-first.ko.md를 읽고 V9부터 재개해 주세요.
V8 백업 검증 후 원장에서 다음 미실행 V9 후보를 확인해 구현·테스트하고 개발 배치 18207에서 실행해 주세요.
한쪽씩 손목에 끼워 양쪽 동시 유지를 확인하고, 매 시연 종료 후 영상과 기록을 갱신해 주세요.
기존 실험 중복 실행과 Codabench 제출은 제외합니다.
```

- [작업 지침](../AGENTS.md) · [V8 백업 검증](initial-experiment/score-first.ko.md#verify) · [V9 실행 준비](initial-experiment/score-first.ko.md#first-run)
- 복원만 원할 때는 `V8 고정 백업 복원 및 검증까지만 진행해 주세요.` 입력
