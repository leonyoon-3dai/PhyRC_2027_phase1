# Atlas 관제실 운영

[비공개 관제실](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/)은 로그인한 소유자에게 좌우 시연을 표시합니다. 양쪽 5분할 영상은 각 시연의 0스텝부터 20 Hz로 반복 재생됩니다. 관제실이 상태를 읽는 주기는 3.5초입니다. 새 스텝까지 담은 영상이 준비되면 다음 반복에서 이어진 구간을 볼 수 있습니다. 한쪽에서 새 시연이 시작되면 그쪽 영상도 새 시연의 0스텝부터 재생됩니다.

## 같은 호스트에서 실행

저장소 루트에서 실행합니다. 이미 가동 중인 수집기는 기존 회차를 계속 사용합니다.

```bash
participant/observatory/start.sh
participant/ops/start_atlas_backup.sh
participant/ops/start_dressing_atlas.sh
systemctl is-active phyrc-atlas-origin phyrc-atlas-tunnel phyrc-dressing-atlas phyrc-atlas-backup
```

GPU·VRAM과 각 레인의 전이 수를 5초마다 읽습니다. 전이/분은 최근 최대 5분의 실제 전이 증가량이며 첫 30초는 측정 대기입니다. 수집이 정체되면 0에 가까워집니다. 경과 시간은 실제 시간이며, 시뮬레이션 시간은 20 Hz 기준입니다. 최근 모델 응답과 시뮬레이터의 명령 처리 시간은 각각 해당 호출의 실측값입니다. 30초 성능 표본은 `output/atlas-performance/samples.sqlite3`에 남깁니다. 필요할 때 시스템 서비스 저널과 비공개 실행 로그를 따로 확인합니다.

## 클린 서버와 HTTPS 연결

먼저 [저장 상태와 모델 환경](atlas-server.ko.md)을 복원합니다. 기존 Pilot 영상을 새 서버에 재생성하려면 HF 인증 후 저장소 루트에서 `python3 scripts/render_pilot45.py`를 실행합니다. 그 다음 위의 표시 서비스와 수집기를 시작합니다.

이 배포는 루프백 포트 8775에 인증된 읽기 전용 원본 서버를 두고, Cloudflare Quick Tunnel을 통해 비공개 Site에서 연결합니다. 터널 프로세스가 새로 시작되면 주소가 바뀝니다. **터널이 바뀌거나 GPU 호스트를 교체했을 때 한 번**, 이 Site의 런타임 설정에서 `PHYRC_ORIGIN`을 새 HTTPS 터널 주소로 갱신하고 같은 Site 버전을 다시 배포합니다. 새 호스트에서 생성한 `~/.config/phyrc/origin-key`는 `PHYRC_ORIGIN_KEY` 시크릿에 연결합니다. 작업 시 시크릿을 로그·대화·저장소에 출력하지 않습니다. 관람 주소와 시연 번호는 유지됩니다. 수집·백업은 관람 연결과 독립적으로 동작합니다.

```bash
journalctl -u phyrc-atlas-tunnel -b --no-pager | rg -o 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1
```

소유자 전용 Sites 프로젝트 ID는 `appgprj_6b0ccd76fac48191a4f9b90d91fa0790`입니다. 수정 시 기존 Site의 소스에서 `dashboard/`의 프런트엔드와 `dashboard/pilot45/`를 저장소 파일로 갱신한 뒤 `node build.mjs`와 비공개 배포를 사용합니다. 배포 후 상태 JSON, 양쪽 JPEG 또는 MP4, Pilot 25 영상의 바이트 범위 응답을 확인합니다. HDF5와 actor 세션은 중계 경로 밖에 둡니다.

## 종료 시연 갤러리

[종료 시연 갤러리](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/)는 Atlas 번호가 큰 순서로 종료 시연을 보여줍니다. 카드를 누르기 전에는 마지막 관측의 작은 정지 화면을 보여줍니다. **전체 전이 GIF 재생**을 누르면 선택한 한 편만 재생합니다. 시연이 열 개를 넘으면 **이전 시연 더 보기**로 이어집니다. 시연 제목의 링크로 특정 회차를 다시 열 수 있습니다.

카드의 **실행 시간**은 초기화를 포함해 회차 시작부터 마감까지 걸린 실제 시간입니다. **시뮬레이션**은 실행한 전이 수를 20 Hz로 나눈 시간입니다. GIF에는 768×552 원본의 다섯 카메라가 들어갑니다. 0에서 N까지 진행한 시연이면 최초 관측을 포함해 N+1프레임이며, 각 프레임을 0.05초 동안 표시합니다. **로컬 평가**는 유효한 종료 평가에서 읽습니다. 같은 번호로 재시도하면 각 시도의 종료 기록과 영상을 같은 번호 아래에 표시합니다.

### 사용자가 추가를 요청했을 때

GPU 서버의 저장소 또는 종료 기록과 원본 MP4를 복사한 작업 공간에서 실행합니다. Python 3.11 이상과 FFmpeg(`ffmpeg`, `ffprobe`)를 사용합니다. 최초 여섯 편은 FFmpeg 7.1에서 검증했습니다. 아래의 `--through 6`을 요청받은 마지막 Atlas 번호로 바꿉니다. 실행 중인 회차는 다음 요청 때 종료 여부를 다시 확인합니다.

```bash
gallery_dir=$(mktemp -d)
python3 participant/ops/publish_atlas_gallery.py "$gallery_dir" --fetch-catalog
python3 participant/ops/atlas_gallery.py \
  --state output/atlas-live/state.json --media-dir output/atlas-live/runs \
  --output "$gallery_dir" --through 6
python3 participant/ops/publish_atlas_gallery.py "$gallery_dir"
python3 participant/ops/publish_atlas_gallery.py "$gallery_dir" --verify
```

첫 명령은 기존 목록만 받습니다. 변환기는 새로 종료한 시도의 QC와 20 Hz 원본 MP4를 확인하고, GIF를 디코딩해 프레임 수와 각 프레임의 시각을 검증합니다. 게시 도구는 새 GIF와 마지막 프레임 미리보기의 크기·SHA-256을 확인한 뒤 목록을 교체합니다. 원본 MP4가 아직 생성 중이면 변환이 끝난 뒤 같은 작업을 다시 실행합니다. 동시에 다른 게시가 먼저 끝났다면 새 작업 디렉터리에서 최신 목록을 받아 다시 실행합니다.

게시 도구는 소유자 전용 Site의 서비스 토큰을 숨김 입력으로 받습니다. 비대화형 실행은 `ATLAS_SITE_TOKEN`을 비밀 환경 변수로 전달할 수 있습니다. 갤러리 영상과 목록은 Site의 비공개 R2 바인딩 `BUCKET`에 보관되므로 GPU 서버를 끈 뒤에도 열립니다. **MP4 보기**는 수집 서버의 원본을 엽니다. 갤러리 자료는 수집 서비스의 실행 주기와 별도로 게시합니다.

Site 복원 시에는 기존 프로젝트의 R2 바인딩과 `ATLAS_GALLERY_WRITE_KEY` 시크릿을 연결합니다. 서비스 토큰을 교체했다면 같은 토큰을 키로, UTF-8 문자열 `phyrc-atlas-gallery/publish/v1`을 메시지로 사용한 HMAC-SHA256의 소문자 16진수 값을 Site 시크릿에 갱신한 뒤 비공개로 배포합니다.
