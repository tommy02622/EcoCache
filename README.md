# EcoCache

> 교내 공지와 학사 정보를 대상으로, 반복 질의에는 QA semantic cache를 우선 적용하고 신뢰도가 낮으면 문서 검색으로 보완하는 RAG 질의응답 시스템

**탄소중립 INNOVATION ACADEMY 6기 팀 프로젝트 · 2026 우수상**

## 문제 정의

학생은 신청 기간, 대상, 제출 절차처럼 공지문에 흩어진 정보를 반복해서 찾아야 합니다. EcoCache는 공지와 QA 데이터를 벡터 검색 가능한 지식베이스로 구성하고, 이전 질문과 충분히 유사한 요청은 캐시 답변을 재사용합니다. 캐시 신뢰도가 낮은 경우에는 원문 문서 검색으로 내려가 출처와 함께 답변합니다.

## 핵심 구조

```text
사용자 질문
  -> 질문 임베딩 1회 생성
  -> QA semantic cache 검색
  -> cache hit: 캐시 답변과 출처 반환
  -> cache miss: Qdrant 문서 검색
  -> LLM 생성 또는 검색 기반 fallback
  -> 답변, 출처, 검색 지표 반환
```

- 질문 벡터를 QA cache와 documents 검색에서 재사용해 중복 임베딩을 줄였습니다.
- cache hit 시에는 LLM 호출 없이 QA 답변과 출처를 반환합니다.
- cache miss 시에는 Qdrant 문서 검색 결과를 LLM context로 전달하며, LLM을 사용할 수 없을 때는 검색 기반 fallback 답변을 반환합니다.
- 각 요청에서 검색 출처, 유사도, 지연 시간, CO2 추정치를 기록할 수 있도록 응답 구조를 분리했습니다.

## 기술 스택

| 영역 | 사용 기술 |
| --- | --- |
| Language | Python |
| Retrieval | LangChain, Qdrant |
| Embedding | `dragonkue/BGE-m3-ko` |
| Generation | LM Studio local server, Qwen2.5-7B-Instruct (선택) |
| Evaluation | 자체 평가셋, retrieval sweep, chunk sweep |
| Carbon monitoring | CodeCarbon, pynvml, 고정 탄소 집약도 조건 |

## 실험 결과

서로 다른 목적의 실험이므로, 아래 수치는 같은 실험으로 합산하거나 직접 비교하지 않습니다.

### 1. RAG 검색 파라미터 튜닝

정답 문서 ID가 있는 42문항을 포함한 50문항 평가셋으로 `top_k`, QA cache threshold, chunk 설정을 비교했습니다. 이 실험에서는 LLM 생성을 제외하고 검색 품질과 캐시 동작을 검증했습니다.

| 최종 적용 후보 | Top-1 Accuracy | Top-3 Accuracy | Cache Hit Rate | Wrong Cache Hit | Source URL OK | 평균 지연 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `top_k=5`, `threshold=0.75`, `chunk=2000/200` | 85.71% | **90.48%** | 26% | **0건** | 100% | 98.2 ms |

핵심 판단은 캐시 히트율만 높이는 것이 아니라, 잘못된 캐시 답변이 없는 설정을 선택하는 것이었습니다. `threshold=0.70`은 캐시 히트율이 34%였지만 오답 캐시가 1건 발생해 적용 후보에서 제외했습니다.

### 2. 25문항 서비스형 검색 검증

QA cache 우선 검색과 document fallback 구조를 25문항으로 검증했습니다.

| 지표 | 결과 |
| --- | ---: |
| Source accuracy | **24 / 25 (96.0%)** |
| Document hit rate | **20 / 21 (95.2%)** |
| QA cache hit | 6 / 25 |
| Documents fallback | 19 / 25 |
| Average top-1 similarity | 0.6898 |

### 3. 탄소 적응형 캐시 정책 평가

RTX 3050 Laptop GPU, 탄소 집약도 `430 gCO2/kWh` 고정, 50문항 조건에서 baseline과 CIASC 정책을 비교했습니다. `alpha=0.50`이 단일 실행 기준에서 정확도, 캐시율, CO2의 균형이 가장 안정적이었습니다.

| 설정 | Source accuracy | Cache hit rate | 평균 지연 | 총 CO2 |
| --- | ---: | ---: | ---: | ---: |
| B2 fixed threshold | 68.0% | 2.0% | 17,435 ms | 1.1268 g |
| CIASC `alpha=0.50` | **92.0%** | **30.0%** | **15,060 ms** | **0.9246 g** |

B2 대비 `alpha=0.50` 설정은 source accuracy를 68.0%에서 92.0%로 높였고, 단일 실행 기준 총 CO2는 약 **17.9%** 낮았습니다.

> CO2는 사용 에너지와 탄소 집약도를 곱해 산정한 값입니다. 노트북 전원 모드, 발열, 백그라운드 작업에 영향을 받으므로 논문 및 후속 실험에서는 동일 조건의 반복 측정 평균으로 해석해야 합니다.

## 브랜치 안내

구현과 평가 결과가 목적별 브랜치에 정리되어 있습니다.

| 브랜치 | 내용 |
| --- | --- |
| [`feat/langchain-rag`](../../tree/feat/langchain-rag) | RAG 서비스 구조, 웹 데모, retrieval·chunk·split-top-k 튜닝 |
| [`feat/eval-pipeline`](../../tree/feat/eval-pipeline) | B1/B2/CIASC 50문항 평가 파이프라인과 탄소 로그 |
| [`develop`](../../tree/develop) | 초기 통합 개발 내용 |
| [`main`](../../tree/main) | 프로젝트 안내와 진입점 |

### 주요 문서

- [RAG 파이프라인 설계](../../blob/feat/langchain-rag/docs/langchain_rag_pipeline.md)
- [RAG 튜닝 결과](../../blob/feat/langchain-rag/rag/retrieval_tuning_result.md)
- [CIASC 고정 alpha 평가 결과](../../blob/feat/langchain-rag/docs/ciasc_fixed_alpha_results_20260503.md)
- [탄소 측정 방식](../../blob/feat/eval-pipeline/docs/carbon_monitor.md)

## 실행 예시

RAG 파이프라인은 `feat/langchain-rag` 브랜치에서 확인할 수 있습니다.

```powershell
git checkout feat/langchain-rag
pip install -r requirements.txt

$env:QDRANT_LOCAL_PATH=(Resolve-Path ".").Path + "\qdrant_local"
python -m rag.langchain_pipeline "졸업 이수학점이 어떻게 되나요?"
```

LLM 생성 없이 검색 결과만 검증하려면 아래처럼 실행합니다.

```powershell
python -m rag.langchain_pipeline "졸업 이수학점이 어떻게 되나요?" --no-generate
```

## 한계와 다음 단계

- 현재 실험의 핵심은 retrieval와 cache 정책 검증이며, 일부 평가에서는 LLM 생성 단계를 제외했습니다.
- 탄소 측정값은 하드웨어 및 실행 환경에 민감하므로, 후속 연구에서는 동일 조건 반복 측정과 평균·분산 보고가 필요합니다.
- 넓은 범위의 일반 주제형 질문은 특정 공지 문서 하나로 수렴하기 어려워, metadata filter와 reranker를 다음 개선 항목으로 두었습니다.
