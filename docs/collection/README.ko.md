# 데이터 수집 · 어떤 동작을 학습에 썼나

[프로젝트 홈](../../README.md) / [연구 목차](../README.md) / **시연 데이터**

| 수집 방법 | 로봇에 전달한 입력 | 남긴 자료 |
| --- | --- | --- |
| 사람 원격 조작 | 조작자가 본 카메라와 키보드 명령 | [최초 파지·들기·운반 영상](../gallery/20261026-human-pickup-transport.ko.md) |
| Astra·Sol 조작 | 공개 카메라와 로봇 상태 → 양팔 행동. Atlas는 중간 자세에서 재시도한 계보를 보존 | [대표 영상](../gallery/pilot45/README.ko.md) · [Atlas 데이터 지도](../first-submission/data.ko.md#atlas) |
| Episode Studio | 채팅 지시 또는 사람이 버튼으로 지정한 속도와 시간 | [현재 마찰 조건의 독립 시연 6건](../first-submission/data.ko.md#studio) · [조작 화면](../active/episode-studio.ko.md) |

각 전이는 움직이기 직전의 관측과 실제 행동을 짝지은 0.05초 기록이다. 같은 부모에서 분기한 시연은 함께 묶고, 움직임이 검증된 구간을 고른다. [선별 목록](../initial-experiment/selection.json) · [분할과 원본](../first-submission/data.ko.md)

<a id="human"></a>

### 사람이 조작한 파지와 운반

https://github.com/user-attachments/assets/2ee18ac1-3eae-4fd1-9dab-5a6b09908d7c

<a id="pilot"></a>

### Pilot 2 · 테이블 픽업

https://github.com/user-attachments/assets/cb9d17af-5442-43c5-a6c0-b5240db5303b

<a id="studio"></a>

### Episode Studio · 옷단 정렬과 들기

https://github.com/user-attachments/assets/e73480ef-0b93-4554-9b36-3de77c4c2c2f

[수집기 운용 안내](../ASTRA.md)
