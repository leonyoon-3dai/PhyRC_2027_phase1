# Atlas 관제실 운영

[비공개 관제실](https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/)은 로그인한 소유자에게 좌우 시연을 표시합니다. GPU 호스트가 만든 상태와 공개 카메라 5개만 중계합니다. 3.5초마다 상태를 읽고, 새 영상이 준비된 뒤 해당 요소만 교체합니다. GPU 서버와 연결이 끊기면 관측 시각과 연결 상태를 확인할 수 있습니다.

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
