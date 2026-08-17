---
name: menu-er-evaluate
description: "메뉴 엔티티 리졸루션 결과(클러스터 품질, 정제 룰 커버리지, 온톨로지 일관성)를 평가하고 원인별로 재작업을 위임하는 절차. 골드셋이 없을 때 LLM이 직접 샘플 페어를 판정해 골드셋을 구축하고, 정밀도/재현율 근사치를 계산하며, 차돌박이처럼 업종 맥락에 따라 다른 상품을 가리키는 교차-업종 과병합 후보를 탐지한다. '이터레이션 평가', '클러스터 품질 검토', '골드셋 확장', '정밀도 재현율 확인', '재작업 위임', '주재료형 메뉴 탐지' 요청 시 사용한다."
---

# Menu ER Evaluate — 품질 평가·골드셋 구축·재작업 위임 절차

Evaluator는 이 팀에서 유일하게 파이프라인 전체(산출물①②③)를 가로질러 보는 역할이다. 매 이터레이션 끝에서 세 산출물을 함께 점검하고, 문제의 **원인**을 진단해 해당 팀원에게만 정확히 위임한다 — "결과가 안 좋다"가 아니라 "왜 안 좋은지, 누구 책임 범위인지"를 판단하는 것이 핵심이다.

## 1. 골드셋이 없을 때: 초기 골드셋 구축

라벨 데이터가 없으므로 이터레이션 1에서 직접 판정한다.

```
python ../menu-er-pipeline/scripts/gold_sample.py \
  --scored-pairs _workspace/entity_resolution/{iter}_scored_pairs.csv \
  --threshold <현재 cluster_threshold> \
  --n-boundary 20 --n-random 10 \
  --output _workspace/entity_resolution/{iter}_gold_candidates.csv
```

threshold 근처 쌍(가장 판정이 애매한 경계 사례)을 우선 샘플링한다 — 이런 쌍이 가장 정보량이 크다(threshold와 먼 쌍은 대부분 명백하므로 판정 가치가 낮다).

각 쌍에 대해 `raw_a`/`raw_b`(정규화 전 원문)를 직접 비교해 **같은 상품(same)인지 다른 상품(different)인지** 판정하고 `verdict`, `rationale` 컬럼을 채운다. 판정 기준: 매장에서 실제로 같은 메뉴를 주문한 것으로 볼 수 있으면 same(속성 차이는 same — "ICE 아메리카노"와 "HOT 아메리카노"는 온도만 다른 같은 품목이므로 same), 다른 재료/조리법의 별개 메뉴면 different.

판정이 끝나면 `_workspace/entity_resolution/gold_pairs.csv`(누적 파일, 최초 실행 시 헤더 생성)에 append한다 — **덮어쓰지 않는다**. pair_key(`id_a:id_b`)가 이미 있으면 skip해 중복 판정을 막는다. 이 파일은 사람이 검토할 수 있도록 원문(raw_a/raw_b)과 rationale을 반드시 포함한 상태로 남긴다.

이후 이터레이션에서는 `gold_sample.py --exclude-ids`에 기존 골드셋의 pair_key 목록을 넘겨 중복 샘플링을 피하고, 매번 소량(10~15쌍)씩 추가해 골드셋을 키운다.

## 2. 정밀도/재현율 근사치 계산

```
python scripts/precision_recall.py \
  --gold _workspace/entity_resolution/gold_pairs.csv \
  --clusters data/entity_resolution/entity_clusters.csv
```

이 값은 **골드셋에 라벨된 표본에 대해서만** 계산되는 근사치다 — 전체 모집단 지표가 아님을 사용자와 팀원에게 항상 명시한다. 표본이 20쌍 미만이면 신뢰도가 낮으므로 "참고용"으로만 보고한다.

## 3. 산출물별 품질 검토 체크리스트

### 산출물① 클러스터 품질
- `cluster_stats.csv`에서 크기가 큰 클러스터의 `example_members`를 훑어 서로 다른 메뉴가 섞여 있으면 **과병합**.
- 정규화된 base_name이 동일하거나 char_bigram_jaccard가 0.9 이상인 쌍이 서로 다른 cluster_id에 있으면 **과분할**.
- 원인 후보: threshold가 너무 낮음(과병합)/너무 높음(과분할) → Clusterer, 유사도 신호 자체가 왜곡됨 → Scorer, 애초에 같은 블록에 안 들어가서 후보쌍조차 안 됨(과분할의 흔한 원인) → Blocker.

#### 3-1. 교차-업종 과병합 탐지 (차돌박이 패턴)

문자열이 완전히 동일해서 유사도 신호로는 절대 잡히지 않는 특수한 과병합 유형이 있다 — "차돌박이"가 마라탕집에서는 재료, 소고기집에서는 구이 메뉴로 쓰이는 경우처럼, 같은 표기가 업종 맥락에 따라 다른 상품을 가리키는 패턴이다. 매 이터레이션 클러스터링 직후 다음을 실행해 후보를 찾는다:

```
python scripts/detect_cross_category_clusters.py \
  --clusters data/entity_resolution/entity_clusters.csv \
  --min-count-per-category 2 \
  --output _workspace/entity_resolution/{iter}_cross_category_candidates.csv
```

후보가 나오면 **직접 판단하지 않는다** — 진짜 맥락 의존 상품인지(다른 가격대/판매 단위/역할) 아니면 단순 업종 태그 노이즈인지 구분하는 것은 `menu-ontology-build` 스킬 Phase C의 몫이므로, 후보 목록을 ontology-builder에게 그대로 넘긴다. 임의로 재분류를 지시하지 않는다 — 잘못 판단하면 업종 태그가 튄 것뿐인 진짜 동일 메뉴까지 과분할된다.

### 산출물② 정제 룰 커버리지
- `oov_report.csv`의 미상 토큰 비율 = `oov_unique_tokens` / 전체 고유 토큰 수. 비율이 높거나 이전 이터레이션 대비 늘었으면 → Dictionary Curator.
- `ruleset.md`가 최신 상태인지(이번 이터레이션에 규칙이 바뀌었는데 기록이 안 됐는지) 확인 → 미기록이면 Normalizer에게 문서화 요청.

### 산출물③ 온톨로지 일관성
- `product_ontology.json`의 `tree`를 훑어 노드 중복/분류 불일치가 있으면 → Ontology Builder.
- `attribute_coverage`가 낮거나(속성이 base_name에 계속 섞여 나오는 패턴 반복) → Ontology Builder(스키마 확장) *그리고* Normalizer(재정규화)에게 함께 알린다 — 이 케이스는 두 팀원 모두의 재작업이 필요한 유일한 경로다.

## 4. 재작업 위임 결정 트리

```
클러스터 품질 문제?
├─ 과병합 + threshold가 최근에 낮춰졌음 → Clusterer (threshold 상향)
├─ 과병합 + 특정 신호(예: char_bigram)가 짧은 이름에서 과대평가 → Scorer (가중치 조정)
├─ 과분할 + 같은 블록에 애초에 없었음 → Blocker (블로킹 키 재설계)
├─ 과분할 + threshold가 너무 높음 → Clusterer (threshold 하향)
└─ 표기 차이가 사전에 없어서 정규화가 안 됨 → Dictionary Curator

정제 룰 커버리지 낮음 → Dictionary Curator (OOV 리포트 기반 확장)
온톨로지 일관성/속성 커버리지 문제 → Ontology Builder (+필요 시 Normalizer 재정규화)
교차-업종 과병합 후보 발견(차돌박이 패턴) → Ontology Builder (진위 판단 + context_dependent_items 등록, 확정되면 Clusterer가 재분류 실행)
```

한 이터레이션에 여러 원인이 겹칠 수 있다 — 이 경우 모두에게 위임하되, 각자에게 **정확히 무엇을 근거로 어떤 변경을 기대하는지** SendMessage에 명시한다. 막연히 "품질을 개선해달라"고 하지 않는다.

## 5. 지표 기록

매 이터레이션 종료 시 반드시 기록한다:

```
python scripts/metrics_log.py --log-path _workspace/entity_resolution/metrics_log.csv \
  --rule-version <dict-curation/normalizer 버전> \
  --blocking-key-version <blocker 버전> \
  --similarity-weights '<weights.json 내용>' \
  --cluster-threshold <threshold> \
  --foreign-dict-count <foreign_word_dict.json entries 수> \
  --abbr-dict-count <abbreviation_dict.json entries 수> \
  --n-clusters <cluster_stats.csv 행 수> \
  --avg-cluster-size <평균> \
  --ontology-node-count <tree 내 품목 노드 수> \
  --attribute-coverage <위에서 계산한 값> \
  --precision-est <precision_recall.py 결과> \
  --recall-est <precision_recall.py 결과> \
  --gold-set-size <gold_pairs.csv 행 수> \
  --notes "<이번 이터레이션 요약 + 다음 이터레이션에서 볼 것>"
```

이전 이터레이션 대비 지표가 개선되지 않았는데 재작업을 반복하고 있다면(같은 유형 위임이 2회 이상 실패), 사용자에게 상황을 보고하고 방향 전환(예: 가중치 전면 재설계, threshold 탐색 범위 확대)을 제안한다.

## 오케스트레이터 겸임

Evaluator는 평가자이면서 이 팀의 감독자다 — 파이프라인 전체 조율(다음 이터레이션 시작 시점 판단, 팀원 유휴 감지, 사용자 보고)은 `menu-entity-resolution` 오케스트레이터 스킬의 Phase 정의를 따른다.
