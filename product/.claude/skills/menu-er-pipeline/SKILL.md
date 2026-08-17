---
name: menu-er-pipeline
description: "메뉴명 엔티티 리졸루션의 전처리(정규화)·블로킹·유사도 계산·클러스터링 4단계와 맥락 의존 품목 재분류를 실행하는 절차. '메뉴명 정규화', '블로킹 후보쌍 생성', '유사도 스코어링', '메뉴 클러스터링', '블로킹만 다시', '유사도 가중치 조정', '클러스터링 threshold 조정', '주재료형 메뉴 재분류 실행' 요청 시 이 스킬의 스크립트를 사용한다. 산출물①(엔티티 클러스터)과 산출물②(정제 룰)의 실행 엔진이다."
---

# Menu Entity-Resolution Pipeline — 정규화·블로킹·유사도·클러스터링 실행 절차

정규화(Normalizer)·블로킹(Blocker)·유사도(Scorer)·클러스터링(Clusterer) 4개 팀원이 공유하는 절차 스킬이다. 4단계 모두 `scripts/`의 순수 표준 라이브러리 Python 스크립트로 구현되어 있다 — 외부 패키지 설치가 필요 없어 어떤 환경에서도 즉시 실행된다. 각 팀원은 판단(어떤 파라미터를 쓸지, 결과가 이상하면 무엇을 바꿀지)을 담당하고, 스크립트는 계산을 결정론적으로 수행한다.

## 왜 순수 표준 라이브러리인가

pandas/rapidfuzz/sentence-transformers 같은 패키지는 설치·네트워크 상태에 따라 실패할 수 있고, 하네스가 "설치가 안 돼서 못 돌렸다"는 상태에 빠지면 반복 이터레이션이라는 핵심 가치가 무너진다. 그래서 Jaccard/Levenshtein/TF-IDF는 모두 `csv`/`json`/`math`/`collections`만으로 구현했다. 유사도 신호 중 "semantic" 항목은 진짜 임베딩이 아니라 정규화된 토큰 집합의 Jaccard(`token_jaccard_semantic_proxy`)다 — 사전으로 이미 정준화된 토큰들의 순서 무관 일치도를 보는 것으로, 문자 bigram 신호와는 다른 관점을 제공한다. 만약 실행 환경에 `sentence-transformers` 등이 이미 설치되어 있다면 Scorer가 별도로 임베딩 코사인 유사도를 4번째 신호로 추가해도 되며, 이 경우 `_workspace/entity_resolution/metrics_log.csv`의 notes 컬럼에 `embedding_mode=model`을 반드시 남긴다(기본은 `embedding_mode=ngram_fallback`).

## 파이프라인 개요

```
원본 CSV (data/naver_menu_dataset.csv)
    │  [Normalizer] normalize.py  ← foreign_word_dict.json, abbreviation_dict.json, product_ontology.json(attribute_schema)
    ▼
normalized.csv (base_name + attributes_json 분리)  +  oov_report.csv
    │  [Blocker] blocking.py
    ▼
candidate_pairs.csv  +  block_stats.csv
    │  [Scorer] similarity.py  ← weights.json
    ▼
scored_pairs.csv
    │  [Clusterer] clustering.py  ← threshold
    ▼
entity_clusters.csv (산출물①)  +  cluster_stats.csv
```

## 1. Normalizer 절차

```
python scripts/normalize.py \
  --input <원본 CSV> \
  --foreign-dict <data/entity_resolution/normalization_rules/foreign_word_dict.json> \
  --abbr-dict <data/entity_resolution/normalization_rules/abbreviation_dict.json> \
  --ontology <data/entity_resolution/product_ontology.json> \
  --output _workspace/entity_resolution/{iter}_normalized.csv \
  --oov-output _workspace/entity_resolution/{iter}_oov_report.csv
```

- `--ontology`는 온톨로지 설계자가 미리 만들어 둔 `attribute_schema`(예: `{"온도": {"values": ["ICE","HOT"]}}`)를 읽어, 수식어 토큰을 base_name에서 분리해 `attributes_json` 컬럼(`{"온도":"ICE"}` 형태)으로 보존한다 — 버리지 않는다. 이터레이션 1에서는 온톨로지 설계자가 만든 최소 seed 스키마만 있어도 되며, 트리(`tree`)는 비어 있어도 무방하다.
- `oov_report.csv`에 등장하는 토큰(빈도순 정렬)은 사전에 없는 신규 표기 후보다. 빈도 상위 항목을 사전 관리자에게 SendMessage로 전달한다.
- 처리 후 `--stderr`에 찍히는 `oov_unique_tokens` 수가 이전 이터레이션보다 늘었는데도 사전이 갱신되지 않았다면, 사전 관리자에게 재작업을 요청할 신호다.
- **적용한 규칙을 산출물②로 기록한다**: 이번 이터레이션에서 어떤 정규화 규칙(특수문자 제거, 괄호 분리, 속성 분리 기준)을 적용했는지 `data/entity_resolution/normalization_rules/ruleset.md`에 사람이 읽을 수 있는 문서로 남긴다. 새 이터레이션에서 규칙이 바뀌면 버전을 올리고(`rule_version`), 변경 사유를 한 줄로 남긴다 — 이 버전 문자열이 `_workspace/entity_resolution/metrics_log.csv`의 `rule_version` 컬럼에 그대로 들어간다.
- 새로운 속성값(스키마에 없는 값)을 발견했다고 판단되면(예: "곱빼기", "매운맛" 같은 반복 등장 수식어가 base_name에 계속 섞여 유사도를 떨어뜨리는 경우) 온톨로지 설계자에게 attribute_schema 확장을 요청한다.

## 2. Blocker 절차

```
python scripts/blocking.py \
  --input _workspace/entity_resolution/{iter}_normalized.csv \
  --key-mode token \
  --max-block-size 60 \
  --pairs-output _workspace/entity_resolution/{iter}_candidate_pairs.csv \
  --stats-output _workspace/entity_resolution/{iter}_block_stats.csv
```

- `--key-mode token`: base_name의 첫 토큰을 블로킹 키로 사용(기본, 빠르고 해석 쉬움). `--key-mode sorted-neighborhood`: 정렬 후 슬라이딩 윈도우(`--window`)로 근접 비교 — 첫 토큰이 갈리는 표기 변형(어순이 다른 다어절 메뉴명 등)을 잡을 때 보완적으로 사용.
- 블록 크기가 `--max-block-size`를 넘으면 스크립트가 2차 키(두 번째 토큰 또는 길이)로 자동 재분할하고 `block_stats.csv`의 `was_resplit_from`에 부모 블록을 남긴다. stderr의 `resplit_blocks` 수가 0이 아니면 결과를 보고 재분할이 의미 있게 됐는지(같은 메뉴가 다른 재분할 블록으로 흩어지지 않았는지) 직접 확인한다.
- 블록 크기 분포가 한쪽으로 심하게 쏠려 있으면(예: 특정 블록이 전체 후보쌍의 절반 이상을 차지) 블로킹 키 설계 자체를 바꿀지 판단한다 — 재분할로 해결이 안 되면 `--key-mode`를 바꾸거나 첫 토큰 대신 정규화된 base_name 앞 2글자 등 새 키 전략을 시도하고, 이 경우 `blocking_key_version`을 올린다.

## 3. Scorer 절차

```
python scripts/similarity.py \
  --pairs _workspace/entity_resolution/{iter}_candidate_pairs.csv \
  --weights _workspace/entity_resolution/similarity_weights.json \
  --output _workspace/entity_resolution/{iter}_scored_pairs.csv
```

`_workspace/entity_resolution/similarity_weights.json` 형식:
```json
{"char_bigram": 0.25, "levenshtein": 0.25, "token": 0.25, "tfidf": 0.25}
```

- 기본 가중치는 균등(0.25씩)이다. Evaluator가 골드셋 대비 정밀도/재현율을 확인하고 특정 신호가 오판을 유발한다고 판단하면(예: 짧은 이름끼리 char_bigram이 과대평가되어 오병합 유발) 가중치 조정을 요청한다 — Scorer는 요청받은 가중치로 `similarity_weights.json`을 갱신하고 재실행한다.
- `token_jaccard_semantic_proxy`가 다른 신호와 항상 거의 동일한 값을 낸다면(정규화가 이미 표기를 통일시켜 변별력이 없는 상태), 이는 나쁜 신호가 아니라 Normalizer가 일을 잘하고 있다는 뜻이다 — 이 경우 이 신호의 존재 의의는 정규화가 못 잡은 잔여 변형(어순 차이 등)에서 나온다.

## 4. Clusterer 절차

```
python scripts/clustering.py \
  --normalized _workspace/entity_resolution/{iter}_normalized.csv \
  --scored-pairs _workspace/entity_resolution/{iter}_scored_pairs.csv \
  --threshold 0.85 \
  --method connected \
  --clusters-output data/entity_resolution/entity_clusters.csv \
  --stats-output _workspace/entity_resolution/{iter}_cluster_stats.csv
```

- `--method connected`(connected-components): 임계값 이상인 쌍을 모두 하나의 그룹으로 묶는다. 빠르고 단순하지만, 약한 연쇄 연결("A~B 0.86, B~C 0.86, 그러나 A~C 0.3")이 있으면 과병합(A/B/C가 실제로는 2개 엔티티인데 1개로 묶임)을 유발할 수 있다.
- `--method correlation`(pivot 근사 correlation clustering): 각 노드를 순회하며 피벗과 양성 엣지로 직접 연결된 노드만 묶는다 — connected-components보다 연쇄 오염에 덜 취약하지만 실제 동일 엔티티를 여러 클러스터로 쪼갤 수 있다(과분할 위험). Evaluator가 과병합/과분할 중 어느 쪽이 더 문제인지 진단해 method를 선택한다.
- threshold를 바꿀 때마다 `cluster_threshold`를 `_workspace/entity_resolution/metrics_log.csv`에 기록한다.
- `cluster_stats.csv`에서 `size`가 비정상적으로 큰데 `example_members`가 서로 다른 메뉴로 보이면 과병합 의심, 반대로 명백히 같은 메뉴가 서로 다른 cluster_id로 여러 번 나뉘어 있으면(정규화 base_name이 동일한데 클러스터가 다르면 버그, 유사한데 클러터가 다르면 threshold/블로킹 문제) 과분할 의심이다.

### 4-1. 맥락 의존 품목 재분류 (매 이터레이션, 플래그가 있을 때만)

"차돌박이"처럼 표기는 같지만 마라탕집(재료)과 소고기집(구이 메뉴)에서 다른 상품을 가리키는 품목은 문자열 유사도만으로는 절대 분리되지 않는다(정규화 후 완전히 동일한 문자열이므로 유사도가 1.0으로 나와 무조건 병합됨). 위 클러스터링 직후, `product_ontology.json`에 `context_dependent_items`가 하나라도 있으면 반드시 재분류를 실행한다:

```
python scripts/reclassify_flagged.py \
  --clusters data/entity_resolution/entity_clusters.csv \
  --ontology data/entity_resolution/product_ontology.json \
  --output data/entity_resolution/entity_clusters.csv \
  --report _workspace/entity_resolution/{iter}_reclassification_report.csv
```

플래그된 품목명과 `normalized_base_name`이 일치하는 클러스터만 원본 `category`의 대분류(`>` 앞부분) 기준으로 재분류되고, 다른 클러스터는 전혀 영향받지 않는다. `context_dependent_items`가 비어있으면(플래그가 아직 없으면) 이 단계는 건너뛴다 — 이터레이션 1에는 보통 비어있고, Evaluator가 `detect_cross_category_clusters.py`로 후보를 찾아 Ontology Builder가 등록한 뒤부터 다음 이터레이션에 적용된다. 재분류 완료 후 반드시 ontology-builder에게 알려 트리를 갱신하게 한다.

## 데이터 스키마 요약

| 파일 | 핵심 컬럼 |
|------|----------|
| `normalized.csv` | 원본 5컬럼 + `normalized_base_name`, `attributes_json`, `abbr_expanded`, `oov_tokens` |
| `candidate_pairs.csv` | `id_a,id_b,raw_a,raw_b,base_name_a,base_name_b,block_key` |
| `scored_pairs.csv` | candidate_pairs + `char_bigram_jaccard,levenshtein_ratio,token_jaccard_semantic_proxy,tfidf_cosine,ensemble_score` |
| `entity_clusters.csv` (산출물①) | `cluster_id,row_id,store_name,raw_name,normalized_base_name,attributes_json,category` |

모든 스크립트는 `--help` 없이도 인자 이름으로 용도를 알 수 있게 작성했다. 각 스크립트는 stderr에 요약 통계(처리 행 수, 블록/클러스터 수 등)를 출력하므로 실행 직후 반드시 확인한다.
