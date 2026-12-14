# 연구 문서 · 수집에서 평가까지

[프로젝트 홈](../README.md) / [Data Pipeline](data-pipeline/README.md) / [클린 서버에서 시작](initial-experiment/score-first.ko.md) / [V8 분석과 계획](initial-experiment/from-demos-to-submission.ko.md#next-trial)

## 최신 실험 · 2026년 12월 14일

[과정과 결과](initial-experiment/from-demos-to-submission.ko.md) · [개발 영상 18건](initial-experiment/cp3-dec14/README.md#all) · [V6와 V8 비교](initial-experiment/cp3-dec14/README.md#follow) · [실행 원장](initial-experiment/score-first-log.ko.md#v8)

색과 깊이로 옷단을 찾아 두 로봇이 마네킹의 손까지 옮겼습니다. V3~V8의 12회 모두 픽업 5점, 첫 소매 0점이었습니다. 다음 실험은 영상을 검토한 뒤 결정합니다.

[![시연 수집·센서 검증·교정 데이터 생성](assets/data-pipeline.svg)](data-pipeline/README.md)　[발표용 그림과 설명](data-pipeline/presentation.ko.md)

<a id="collection"></a>

## 수집 · 무엇을 기록했나

| 사람의 조작 | GPT의 조작과 복구 | 현행 환경의 독립 시연 |
| --- | --- | --- |
| [![사람이 옷을 집어 운반하는 단계](project/assets/20261026-human-demo-stages.jpg)](collection/README.ko.md#human) | [![Pilot 2의 공개 카메라 영상](table-pickup-pilot/media/data-pilot2-poster.jpg)](collection/README.ko.md#pilot) | [![Studio에서 옷단이 들리는 장면](table-pickup-pilot/media/data-studio-stages.jpg)](collection/README.ko.md#studio) |
| 키보드로 두 로봇을 움직이며 공개 영상과 행동을 기록했습니다. [첫 사람 시연](gallery/20261026-human-pickup-transport.ko.md) | Pilot에서 파지·착의를 시도하고 Atlas에서 복구를 반복했습니다. Atlas 종료 350회 중 292회가 캡처 품질 검사를 통과했습니다. [대표 시연 갤러리](gallery/pilot45/README.ko.md) | 사람이 공개 카메라를 보며 조작한 Studio 6건에 27,633개 전이가 있습니다. [Episode Studio](active/episode-studio.ko.md) |

[수집 방식과 원본 계보](collection/README.ko.md) · [장면별 영상 갤러리](gallery/README.ko.md) · [Atlas 관제실](active/atlas-observatory.ko.md) · [비공개 원본 색인](first-submission/history.json)

## 학습 · 어떤 데이터를 골랐나

| 연구 단계 | 데이터와 확인할 내용 |
| --- | --- |
| [첫 제출](first-submission/README.md) | Studio 5건 학습·1건 검증. 행동 복제 모델의 학습, 공식 환경의 로컬 평가와 제출 기록. |
| [73초 파지 파일럿](table-pickup-pilot/README.md) | 시연 6개의 초기 6,002전이로 학습한 정책을 같은 테이블 배치에서 비교. |
| [Initial Experiment](initial-experiment/README.md) | 두 VLA의 학습과 Astra·SmolVLA 개발 평가 6건. 정식 A/B 평가는 미실시. |

## 실행과 기록 찾기

[공식 환경 설치](competition/SETUP.md) · [정책에 허용된 입력](competition/RULES.md) · [평가 항목과 배점](competition/EVALUATION.md) · [Codex 설치](codex-install.md) · [Codex 인계](../AGENTS.md)

[날짜별 기록·백업](ARCHIVE.md) · [연구 제안서 PDF](first-submission/dressing-policy-research.ko.pdf) · [주최 측 원본 README](../README.upstream.md)
