# Atlas 관제실 운영

[비공개 관제실](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/)은 로그인한 소유자에게 좌우 시연을 표시합니다. 양쪽 5분할 영상은 각 시연의 0스텝부터 20 Hz로 반복 재생됩니다. 관제실이 상태를 읽는 주기는 3.5초입니다. 새 스텝까지 담은 영상이 준비되면 다음 반복에서 이어진 구간을 볼 수 있습니다. 한쪽에서 새 시연이 시작되면 그쪽 영상도 새 시연의 0스텝부터 재생됩니다.

12월 4일 종료 기록과 원격 복구 지점은 [12월 4일 Atlas 마감과 복구](20261204-atlas-review.ko.md)에서 확인합니다. 라이브 카드에서는 부모 시연, 출발 전이, 실제 마지막 명령과 다음 저장 전이를 읽습니다. 감독이 저장한 영상 판독과 피드백은 해당 전이의 프레임에 연결됩니다. 이전 마감은 [12월 2일 마감 화면](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/closeout-20261202.html)에서 열 수 있습니다.

## 같은 호스트에서 실행

저장소 루트에서 실행합니다. 이미 가동 중인 수집기는 기존 회차를 계속 사용합니다.

```bash
participant/observatory/start.sh
participant/ops/start_atlas_backup.sh
participant/ops/start_dressing_atlas.sh
participant/ops/start_atlas_gallery.sh
systemctl is-active phyrc-atlas-origin phyrc-atlas-tunnel phyrc-dressing-atlas phyrc-atlas-backup phyrc-atlas-gallery
```

GPU·VRAM과 각 레인의 전이 수를 5초마다 읽습니다. 전이/분은 최근 최대 5분의 실제 전이 증가량이며 첫 30초는 측정 대기입니다. 수집이 정체되면 0에 가까워집니다. 경과 시간은 실제 시간이며, 시뮬레이션 시간은 20 Hz 기준입니다. 최근 모델 응답과 시뮬레이터의 명령 처리 시간은 각각 해당 호출의 실측값입니다. 30초 성능 표본은 `output/atlas-performance/samples.sqlite3`에 남깁니다. 필요할 때 시스템 서비스 저널과 비공개 실행 로그를 따로 확인합니다.

## 클린 서버와 HTTPS 연결

먼저 [저장 상태와 모델 환경](atlas-server.ko.md)을 복원합니다. 기존 Pilot 영상을 새 서버에 재생성하려면 HF 인증 후 저장소 루트에서 `python3 scripts/render_pilot45.py`를 실행합니다. 복원과 검증이 끝난 뒤 위의 표시 서비스를 시작합니다. 원본 서버는 시작하면 성능 SQLite에 기록하므로, 복원 중에는 원본 서비스를 중지해 둡니다. 수집은 복원 도구의 재개 절차를 따릅니다.

이 배포는 루프백 포트 8775에 인증된 읽기 전용 원본 서버를 두고, Cloudflare Quick Tunnel을 통해 비공개 Site에서 연결합니다. 터널 프로세스가 새로 시작되면 주소가 바뀝니다. **터널이 바뀌거나 GPU 호스트를 교체했을 때 한 번**, 이 Site의 런타임 설정에서 `PHYRC_ORIGIN`을 새 HTTPS 터널 주소로 갱신하고 같은 Site 버전을 다시 배포합니다. 새 호스트에서 생성한 `~/.config/phyrc/origin-key`는 `PHYRC_ORIGIN_KEY` 시크릿에 연결합니다. 작업 시 시크릿을 로그·대화·저장소에 출력하지 않습니다. 관람 주소와 시연 번호는 유지됩니다. 수집·백업은 관람 연결과 독립적으로 동작합니다.

```bash
journalctl -u phyrc-atlas-tunnel -b --no-pager | rg -o 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1
```

소유자 전용 Sites 프로젝트 ID는 `appgprj_6b0ccd76fac48191a4f9b90d91fa0790`입니다. 수정 시 기존 Site의 소스에서 `dashboard/`의 프런트엔드와 `dashboard/pilot45/`를 저장소 파일로 갱신한 뒤 `node build.mjs`와 비공개 배포를 사용합니다. 배포 후 상태 JSON, 양쪽 JPEG 또는 MP4, Pilot 25 영상의 바이트 범위 응답을 확인합니다. HDF5와 actor 세션은 중계 경로 밖에 둡니다.

## 종료 시연 갤러리

한쪽 레인에서 시연이 끝나면 갤러리에 자동으로 등록됩니다. 시연 번호가 큰 순서로 표시하며, 같은 번호의 재시도는 해당 시연 아래에서 시도 번호가 큰 순서로 모아 봅니다. 처음에는 마지막 관측의 작은 정지 화면을 보여주며 **전체 전이 GIF 재생**을 누르면 선택한 한 편을 재생합니다. 시연이 열 개를 넘으면 **이전 시연 더 보기**로 이어집니다. 열어 둔 페이지에도 새 종료 기록이 나타납니다. [종료 시연 갤러리](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/)

카드의 **실행 시간**은 초기화를 포함해 회차 시작부터 마감까지 걸린 실제 시간입니다. **시뮬레이션**은 실행한 전이 수를 20 Hz로 나눈 시간입니다. GIF는 다섯 카메라를 표시합니다. 초기 시연은 768×552, 58번 이후 확대 관제 영상은 1024×552입니다. 0에서 N까지 진행한 시연이면 최초 관측을 포함해 N+1프레임이며, 각 프레임을 0.05초 동안 표시합니다. **로컬 평가**는 유효한 종료 평가에서 읽습니다. 같은 번호로 재시도하면 각 시도의 종료 기록과 영상을 같은 번호 아래에 표시합니다.

### 자동 게시와 서버 이전

위의 `participant/ops/start_atlas_gallery.sh`가 독립 서비스 `phyrc-atlas-gallery`를 설치하고 부팅 시 자동 시작하도록 설정합니다. 최초 설치에서는 터미널의 숨김 입력란에 소유자 Site 서비스 토큰을 입력합니다. 설치 도구는 토큰을 호스트의 `/etc/phyrc-atlas/gallery-site-token`에 root 전용 권한으로 저장하고 systemd가 서비스에 전달합니다. 클린 서버에서는 HF 복원이 끝난 뒤 같은 토큰을 다시 입력합니다.

서비스는 기본 5초 간격으로 로컬 종료 기록을 확인합니다. MP4가 준비 중이면 종료 기록을 먼저 게시합니다. 전수 QC를 통과한 원본이 준비되면 GIF와 마지막 프레임 미리보기를 만들고 프레임 수, 재생 시각과 게시 파일의 크기·SHA-256을 검사해 같은 카드에 추가합니다. 기술 오류로 종료한 시도도 기록에 남습니다. 갤러리는 Site의 비공개 R2 저장소에 보관하며 **MP4 보기**는 수집 서버의 원본을 엽니다. 게시 서비스가 재시작되면 원격 갤러리와 로컬 종료 기록을 대조해 빠진 시도를 채웁니다.

서비스 상태와 최근 게시 결과는 필요할 때 확인합니다.

```bash
systemctl status phyrc-atlas-gallery --no-pager
journalctl -u phyrc-atlas-gallery -n 10 --no-pager
```

Site 복원 시에는 기존 프로젝트의 R2 바인딩 `BUCKET`과 `ATLAS_GALLERY_WRITE_KEY` 시크릿을 연결합니다. 서비스 토큰을 교체했다면 같은 토큰을 키로, UTF-8 문자열 `phyrc-atlas-gallery/publish/v1`을 메시지로 사용한 HMAC-SHA256의 소문자 16진수 값을 Site 시크릿에 갱신하고 비공개로 배포합니다. 이어서 호스트에서 `participant/ops/start_atlas_gallery.sh --set-token`을 실행해 새 토큰을 입력합니다.
