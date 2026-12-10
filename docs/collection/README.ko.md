# 데이터 수집 · 어떤 동작을 학습에 썼나

[프로젝트 홈](../../README.md) / [연구 목차](../README.md) / **시연 데이터**

| 수집 방법 | 로봇에 전달한 입력 | 남긴 자료 |
| --- | --- | --- |
| 사람 원격 조작 | 조작자가 본 카메라와 키보드 명령 | [최초 파지·들기·운반 영상](../gallery/20261026-human-pickup-transport.ko.md) |
| Astra·Sol 조작 | 공개 카메라와 로봇 상태 → 양팔 행동. Atlas는 중간 자세에서 재시도한 계보를 보존 | [대표 영상](../gallery/pilot45/README.ko.md) · [Atlas 데이터 지도](../first-submission/data.ko.md#atlas) |
| Episode Studio | 채팅 지시 또는 사람이 버튼으로 지정한 속도와 시간 | [현재 마찰 조건의 독립 시연 6건](../first-submission/data.ko.md#studio) · [조작 화면](../active/episode-studio.ko.md) |

[![Episode Studio에서 양 로봇이 접근하고 노란 옷단을 맞추는 영상](../table-pickup-pilot/media/data-studio-stages.jpg)](../table-pickup-pilot/media/data-studio-lift.mp4)

각 전이는 **움직이기 직전의 관측과 실제로 실행된 행동**을 짝지은 0.05초 기록이다. 시연을 나눈 뒤 같은 부모의 분기와 재생 구간을 확인하고, 움직임이 검증된 구간만 선별한다. [현재 실험의 선별 목록](../initial-experiment/selection.json) · [원본과 분할](../first-submission/data.ko.md) · [수집기 운용 안내](../ASTRA.md)
