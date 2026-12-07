# PhyRC Episode Studio

Phase 1의 목표는 두 Stretch 4 로봇으로 앉은 마네킹에 셔츠를 입히고 공식 50점을 달성하는 것입니다. 양손은 각 소매로, 머리는 목둘레로 나와야 하며 셔츠 앞면이 앞을 향해야 합니다. 새 수집에서는 사람이 다섯 카메라와 두 로봇 상태를 직접 읽고 동작을 지시합니다. 명령 해석기와 시뮬레이터가 보내는 응답은 웹 화면에 표시됩니다.

[비공개 Episode Studio](https://phyrc-episode-studio.jovial-hero-3705.chatgpt.site)

## 새 물리 조건과 독립 에피소드

공식 체크포인트 3의 셔츠–마네킹 및 천–천 마찰은 0.5입니다. 새 프로필은 [공식 커밋](https://github.com/rirolab/PhyRC_2027_Challenge/commit/2d949c3addc9c224342bf4b9cafbf164d4dcc4cb)의 물리 소스와 실행 중 재질 바인딩을 확인합니다. 과거 0.35 실험, 시작 슬롯과 종료 기록은 [Atlas 보관함](../ARCHIVE.md)에 있습니다.

새 에피소드는 공식 환경을 전이 0에서 초기화한 독립 실행입니다. 에피소드가 열려 있는 동안 화면과 운영 기록은 볼 수 있습니다. 종료 명령을 받으면 완전한 기본 캡처를 한 번 확정하고 해당 에피소드 원본을 비공개 Hugging Face로 전송합니다. 열린 에피소드의 시뮬레이터가 종료되면 실패 상태와 마지막으로 확인한 응답을 남기고 다음 에피소드는 전이 0에서 시작합니다.

## 화면 운용

1. 채팅창에 `에피소드 시작`을 입력합니다. 상태가 지시 대기로 바뀌고 번호와 5개 카메라 영상이 나올 때까지 기다립니다.
2. 예를 들어 `R0 팔 높이를 0.5초 동안 올려` 또는 `R0와 R1을 각각 자기 정면의 반대로 짧게 이동`처럼 로봇과 동작을 입력합니다.
3. 실시간 진행에서 해석된 동작과 시뮬레이터 응답을 확인합니다. 5분할 영상과 로봇별 베이스, 리프트, 팔 신축, 손목, 그리퍼 상태를 보고 다음 동작을 정합니다.
4. `저장` 또는 `종료`를 입력해 현재 에피소드를 확정합니다. `버리기`는 원본을 확정하지 않고 에피소드를 닫습니다. 마감한 다음 `다음 에피소드`를 입력하면 새 시연이 열립니다.

정확한 관리 명령은 바로 처리합니다. 자연어 동작은 GPT‑6.2 Sol Ultra가 지정된 동작과 범위로 해석하고, 코드가 공식 채널 순서의 `float32 (2, 9)` 제어 입력으로 검증하고 실행합니다. GPT에는 이 과정에서 카메라 영상을 전달하지 않습니다. 다음 동작, 착의 성공 여부와 장면의 의미는 운영자가 결정합니다.

## 데이터와 클린 서버

- 운영 DB는 `output/phyrc-interactive-episodes-v1/episodes.sqlite3`입니다. 입력, 실패와 응답은 별도 이벤트로 저장됩니다.
- 종료 원본은 `saved/<episode-id>/` 아래에 에피소드 메타데이터와 두 HDF5, 캡처 정보 파일로 저장됩니다.
- [새 비공개 원본 데이터셋](https://huggingface.co/datasets/leonayoon/phyrc-interactive-episodes-v1)은 에피소드 ID마다 별도 묶음과 메타데이터를 둡니다. 접근 권한이 있는 계정으로 필요한 경로만 받을 수 있습니다.
- 새 호스트에서 새 에피소드부터 수집하려면 코드, GPU 런타임과 Hugging Face 인증을 준비합니다. 비공개 데이터셋의 `software/studio-v1/`에서 코드 패치와 기준 커밋을 받고 Git 작업본에 적용할 수 있습니다. 이전 원본은 특정 시연을 분석할 때 해당 에피소드만 가져옵니다.

```bash
hf auth login
hf download leonayoon/phyrc-interactive-episodes-v1 \
  "episodes/$episode_id/episode.json" "episodes/$episode_id/raw.tar" \
  --repo-type dataset --revision "$episode_revision" --local-dir "$episode_export_dir"
```

`episode_id`와 `episode_revision`은 해당 에피소드의 업로드 영수증에서 확인합니다. 정해진 에피소드 경로의 두 파일만 내려받습니다.

기존 Atlas 백업과 운영 화면은 별도 세대입니다. 기존 출발 슬롯을 새 에피소드의 초기화 입력으로 사용하지 않습니다.

## 호스트 실행과 파일럿

별도 작업본을 준비할 때는 다음 명령으로 코드 두 파일만 받습니다. `manifest.json`의 `base_commit`과 `source_patch_sha256`을 각각 체크아웃의 커밋과 패치의 SHA‑256으로 확인합니다.

```bash
hf download leonayoon/phyrc-interactive-episodes-v1 \
  software/studio-v1/manifest.json software/studio-v1/source.patch \
  --repo-type dataset --local-dir "$studio_release_dir"
git apply --check "$studio_release_dir/software/studio-v1/source.patch"
git apply "$studio_release_dir/software/studio-v1/source.patch"
```

저장소의 GPU 런타임을 준비하고 작업 계정에 Codex 로그인과 비공개 Hugging Face 데이터셋 권한을 설정합니다. 기존 Atlas 수집기는 마감·백업을 끝낸 뒤 멈춥니다. `participant/episode_studio/start.sh`는 전용 시뮬레이터 작업기, 루프백 HTTP, HTTPS 터널, HF 업로드 서비스를 설치합니다. 비공개 Site에는 새 원본 터널과 원본 키를 각각 `PHYRC_EPISODE_ORIGIN`, `PHYRC_EPISODE_KEY`로 설정합니다.

새 GPU 호스트에서 `participant/ops/bootstrap.sh --install`로 공식 런타임을 준비합니다. 변경된 터널 주소는 `journalctl -u phyrc-episode-tunnel -b --no-pager`에서 확인합니다. Site 원본 설정을 바꾼 뒤 같은 비공개 버전을 다시 배포합니다.

파일럿은 별도 테스트 루트에서 에피소드 시작, 다섯 카메라, 명령 해석, 실제 제어 프레임, 종료 저장을 검사할 수 있습니다. 파일럿 검증 기록에는 사용한 물리 프로필과 제어·저장 결과를 남깁니다.
