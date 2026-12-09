# PhyRC Episode Studio

Phase 1의 목표는 두 Stretch 4 로봇으로 앉은 마네킹에 셔츠를 입히고 공식 50점을 달성하는 것입니다. 양손은 각 소매로, 머리는 목둘레로 나와야 하며 셔츠 앞면이 앞을 향해야 합니다. 운영자는 다섯 카메라와 두 로봇 상태를 직접 확인하고 화면의 방향 버튼으로 조작합니다.

[비공개 Episode Studio](https://phyrc-episode-studio.jovial-hero-3705.chatgpt.site)

## 새 물리 조건과 독립 에피소드

공식 체크포인트 3의 셔츠–마네킹 및 천–천 마찰은 0.5입니다. 새 프로필은 [공식 커밋](https://github.com/rirolab/PhyRC_2027_Challenge/commit/2d949c3addc9c224342bf4b9cafbf164d4dcc4cb)의 물리 소스와 실행 중 재질 바인딩을 확인합니다. 과거 0.35 실험, 시작 슬롯과 종료 기록은 [Atlas 보관함](../ARCHIVE.md)에 있습니다.

새 에피소드는 공식 환경을 전이 0에서 초기화한 독립 실행입니다. 에피소드가 열려 있는 동안 화면과 운영 기록은 볼 수 있습니다. 종료 명령을 받으면 완전한 기본 캡처를 한 번 확정하고 해당 에피소드 원본을 비공개 Hugging Face로 전송합니다. 열린 에피소드의 시뮬레이터가 종료되면 실패 상태와 마지막으로 확인한 응답을 남기고 다음 에피소드는 전이 0에서 시작합니다.

## 화면 운용

1. **수집 시작**을 누릅니다. 화면의 경과 시간과 상태를 확인하고 다섯 카메라가 열린 뒤 조작합니다.
2. R0 또는 R1과 조작할 파트를 고릅니다. 속도는 최고 제어 속도 대비 `1–100%`, 동작 시간은 `0.05–1.00초`를 입력할 수 있습니다. 방향 버튼 한 번으로 지정한 조작을 실행합니다. 그리퍼는 열기와 닫기를 선택합니다.
3. **최근 입력·이동**에서 요청과 적용된 전이, 관측된 변화를 확인합니다. 차체 전후좌우는 선택한 로봇이 바라보는 방향을 기준으로 합니다. 로봇 상태 그림은 기본 마네킹 정면을 북쪽으로 두고 차체와 그리퍼의 위치·방위, 높이, 관절값을 표시합니다. 화면의 **북쪽 보정**에 각도를 입력하면 영상으로 판단한 정면에 맞춰 지도를 돌릴 수 있습니다.
4. **저장 후 종료**를 누르면 원본을 확정합니다. 전이 0의 시험은 **저장 없이 종료**할 수 있습니다. 마감 뒤 **수집 시작**을 누르면 새 에피소드가 열립니다.

각 로봇 상태 아래의 손목 그림은 관절마다 보는 방향을 고정합니다. **요**는 위에서 보며 `+`는 왼쪽, **피치**는 옆에서 보며 `+`는 아래, **롤**은 집게 끝에서 팔 쪽으로 보며 `+`는 반시계 방향입니다. 점선은 0° 자세입니다. 각 그림 아래의 방향 버튼은 0°에서 출발하는 예시를 보여 주고, 같은 버튼을 다시 누르면 현재 관절 자세로 돌아옵니다. 실제 이동은 **시뮬레이터 조작**에서 같은 라벨의 버튼으로 실행합니다.

버튼 입력은 공식 채널 순서의 `float32 (2, 9)` 제어값으로 검증한 뒤 시뮬레이터에 직접 전달합니다. 동작 중에는 전이 1개가 0.05초입니다. 처리 중에 새 이동을 보내면 기존 동작이 끝날 때까지 기다려 달라는 응답을 받습니다. 북쪽은 장면 설정의 기본 기준이고, 초기 배치마다 마네킹의 실제 정면은 달라질 수 있습니다. 다음 동작과 착의 결과는 운영자가 판단합니다.

## 데이터와 클린 서버

- 운영 DB는 `output/phyrc-interactive-episodes-v1/episodes.sqlite3`입니다. 입력, 실패와 응답은 별도 이벤트로 저장됩니다.
- 종료 원본은 `saved/<episode-id>/` 아래에 에피소드 메타데이터와 두 HDF5, 캡처 정보 파일로 저장됩니다.
- [새 비공개 원본 데이터셋](https://huggingface.co/datasets/leonayoon/phyrc-interactive-episodes-v1)은 에피소드 ID마다 별도 묶음과 메타데이터를 둡니다. 접근 권한이 있는 계정으로 필요한 경로만 받을 수 있습니다.
- 새 호스트에서 새 에피소드부터 수집하려면 GitHub `main`의 코드, GPU 런타임과 Hugging Face 인증을 준비합니다. 이전 원본은 특정 시연을 분석할 때 [브라우저 인증](#hugging-face-브라우저-인증)을 마친 뒤 해당 에피소드만 가져옵니다.

```bash
hf download leonayoon/phyrc-interactive-episodes-v1 \
  "episodes/$episode_id/episode.json" "episodes/$episode_id/raw.tar" \
  --repo-type dataset --revision "$episode_revision" --local-dir "$episode_export_dir"
```

`episode_id`와 `episode_revision`은 해당 에피소드의 업로드 영수증에서 확인합니다. 정해진 에피소드 경로의 두 파일만 내려받습니다.

기존 Atlas 백업과 운영 화면은 별도 세대입니다. 기존 출발 슬롯을 새 에피소드의 초기화 입력으로 사용하지 않습니다.

## 호스트 실행과 파일럿

새 Ubuntu GPU 호스트에 NVIDIA 드라이버, Docker와 NVIDIA Container Toolkit, Git, Node.js/npm, `uv`, `ffmpeg`, `xauth`, `openssl`을 준비합니다. 작업 계정에는 Docker 실행과 `sudo` 권한이 필요합니다. 에피소드를 시작할 때 남은 GPU 메모리 16 GiB와 가용 RAM 18 GiB를 확인합니다. [GPU 호스트 준비](../competition/SETUP.md#requirements) · [`uv` 준비](../OPERATIONS.md#호스트-도구)

```bash
git clone https://github.com/leonyoon-3dai/PhyRC_2027_phase1.git
cd PhyRC_2027_phase1
export PATH="$HOME/.local/bin:$PATH"
participant/ops/bootstrap.sh --install
```

### Hugging Face 브라우저 인증

클린 서버에서 수집기 작업 계정으로 아래 명령을 실행합니다. Codex가 실행하면 출력된 Hugging Face 공식 로그인 주소와 일회용 코드만 운영자에게 전달합니다.

```bash
hf auth login --format agent
```

운영자는 브라우저에서 Hugging Face 계정으로 로그인하고 일회용 코드를 입력해 요청을 승인합니다. CLI가 인증을 서버에 저장하고 사용 중 액세스 토큰을 자동으로 갱신합니다. 터미널에서 직접 실행할 때는 `hf auth login`에서 브라우저 로그인을 선택합니다. [Hugging Face CLI 로그인 안내](https://huggingface.co/docs/huggingface_hub/v2.5.0/en/guides/cli#hf-auth-login)

수집을 재개하기 전에 같은 작업 계정으로 비공개 데이터셋의 쓰기 권한을 확인합니다. 이 명령은 권한만 조회합니다.

```bash
.venv/bin/python - <<'PY'
from huggingface_hub import HfApi

HfApi().auth_check('leonayoon/phyrc-interactive-episodes-v1', repo_type='dataset', write=True)
print('Hugging Face dataset write access verified.')
PY
```

### 서비스 실행

```bash
participant/episode_studio/start.sh
systemctl is-active phyrc-episode-{worker,origin,tunnel,upload}.service
```

`start.sh`가 작업기, HTTP 원본, 터널과 업로더를 시작합니다. 새 서버의 운영 DB는 새로 초기화됩니다.

기존 [비공개 Site](https://phyrc-episode-studio.jovial-hero-3705.chatgpt.site)의 호스트를 바꿀 때는 아래 순서로 다시 연결합니다.

1. `sudo journalctl -u phyrc-episode-tunnel -b --no-pager`에서 새 `https://…trycloudflare.com` 주소를 확인합니다.
2. Site의 `PHYRC_EPISODE_ORIGIN`에 이 주소를 설정하고, 새 호스트의 `~/.config/phyrc/episode-origin-key` 값은 `PHYRC_EPISODE_KEY` 시크릿에 입력합니다. 키는 자격 증명으로 취급합니다.
3. 기존 저장 버전을 소유자 전용으로 다시 배포합니다. 사이트를 열어 **수집기 연결** 상태와 **시작** 버튼을 확인합니다. 첫 시작을 누르면 공식 마찰 0.5에서 초기화하고 전이 0의 다섯 카메라를 준비합니다.

파일럿은 별도 테스트 루트에서 에피소드 시작, 다섯 카메라, 직접 제어, 실제 제어 프레임과 종료 저장을 검사할 수 있습니다. 파일럿 검증 기록에는 사용한 물리 프로필과 제어·저장 결과를 남깁니다.

[2026년 12월 9일 수집 마감과 클린 서버 인계](../archive/episode-studio-20261209-closeout.ko.md)

[2026년 12월 8일 수집 마감과 클린 서버 인계](../archive/episode-studio-20261208-closeout.ko.md)

[2026년 12월 7일 수집 마감과 클린 서버 인계](../archive/episode-studio-20261207-closeout.ko.md)
