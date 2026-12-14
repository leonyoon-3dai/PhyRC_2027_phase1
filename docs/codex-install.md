# 클린 서버에서 Codex 시작하기

[프로젝트 홈](../README.md) / [V8 이후 인계서](initial-experiment/score-first.ko.md) / [영상 비교](initial-experiment/cp3-dec14/README.md#follow)

새 Ubuntu 서버의 Bash 터미널에서 **설치 → 로그인 → 저장소 복제 → 실행** 순서로 진행합니다. GitHub 코드 블록 오른쪽 위의 복사 버튼을 사용하세요. 이 페이지의 명령만으로 실험이나 제출이 시작되지는 않습니다.

## 1. Codex CLI 설치

**[Node.js 20과 npm으로 Codex CLI 설치하기](codex-install-npm.md)**에서 설치 명령 전체를 한 번에 복사할 수 있습니다. 설치를 마쳤다면 [로그인](#2-로그인)으로 이동하세요.

다른 방법으로는 `curl`과 `git`이 설치된 서버에서 [OpenAI 공식 설치 프로그램](https://developers.openai.com/codex/cli/)을 사용할 수 있습니다. 이미 설치되어 있으면 버전만 확인하세요.

```bash
curl -fsSL https://chatgpt.com/codex/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
codex --version
```

<details>
<summary>curl이나 git이 없을 때 · npm으로 설치할 때</summary>

Ubuntu에서 필요한 도구가 없으면 먼저 설치합니다.

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git
```

기존에 Node.js와 npm을 관리하고 있다면 위 설치 프로그램 대신 아래 명령을 사용할 수 있습니다. 두 방식 중 하나만 선택합니다.

```bash
npm install --global @openai/codex
codex --version
```

V8 복원 중에는 별도로 `npm`이 필요합니다. 실험용 조작기와 독립 판독기는 [고정된 실행 환경](../participant/initial_experiment/restore_runtime.sh)을 사용합니다.

</details>

## 2. 로그인

원격 Jupyter 터미널에서는 [기기 코드 로그인](https://developers.openai.com/codex/auth/)을 사용합니다. 터미널에 표시된 주소를 본인의 브라우저에서 열고 일회용 코드를 입력합니다. 기기 로그인을 지원하지 않으면 브라우저를 열 수 있는 환경에서 `codex login`을 사용합니다.

```bash
codex login --device-auth
codex login status
```

로그인 코드와 토큰은 본인만 사용합니다. 비공개 백업용 Hugging Face 로그인은 [복원 단계](initial-experiment/score-first.ko.md#restore)에서 따로 진행합니다.

## 3. main 복제

복원 도구는 `/home/shadeform/PhyRC_2027_phase1`을 사용합니다. 새 서버에서 한 번만 복제합니다. 이미 복제한 서버에서는 다음 단계로 이동합니다.

```bash
git clone --branch main https://github.com/leonyoon-3dai/PhyRC_2027_phase1.git /home/shadeform/PhyRC_2027_phase1
```

## 4. 스크롤을 유지하며 실행

**이전 서버의 Bash 기본 설정은 새 서버로 넘어오지 않습니다.** `--no-alt-screen`은 터미널의 스크롤 기록을 유지합니다. `--yolo`는 명령 승인 절차와 샌드박스를 해제하므로 외부에서 격리된 전용 서버에서만 사용합니다. [CLI 옵션 설명](https://developers.openai.com/codex/cli/reference/)

```bash
cd /home/shadeform/PhyRC_2027_phase1
codex --yolo --no-alt-screen
```

승인과 샌드박스 기본 설정을 유지하려면 같은 폴더에서 `codex --no-alt-screen`으로 시작합니다.

## 5. Codex에 첫 메시지 보내기

**백업만 확인할 때**

```text
AGENTS.md와 docs/initial-experiment/score-first.ko.md를 읽고 V8까지의 고정 백업을 복원해 주세요. 개발 진단 18건, 후보 ZIP 11개, 학습 번들 2개의 검증 결과를 알려 주세요. 실험이나 제출은 시작하지 마세요.
```

**영상 분석을 마치고 다음 실험을 요청할 때**　대괄호 부분을 직접 작성합니다.

```text
V8 인계서에 따라 복원 상태를 확인하고 필요한 검증을 마쳐 주세요.
제가 본 장면은 [버전·영상 시각·관찰한 움직임]입니다.
다음에는 [바꿀 동작 한 가지]를 시험하고 [비교 기준]으로 V6·V8과 비교해 주세요.
기존 실험을 중복 실행하지 말고 Codabench 업로드는 보류해 주세요.
```

[복원과 검증 순서](initial-experiment/score-first.ko.md#restore) · [V8 실험 기록](initial-experiment/score-first-log.ko.md#v8) · [홈으로](../README.md)
