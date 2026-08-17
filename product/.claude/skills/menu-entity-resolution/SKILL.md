---
name: menu-entity-resolution
description: "메뉴명(원시상품명) 엔티티 리졸루션 파이프라인을 조율하는 오케스트레이터. 정규화·블로킹·유사도·클러스터링을 반복하며 (1) 엔티티 클러스터, (2) 외래어/축약어 사전을 포함한 정규화 룰, (3) 대분류>중분류>품목 온톨로지+속성 스키마를 만든다. 차돌박이처럼 표기는 같지만 업종 맥락(마라탕 재료 vs 소고기 구이)에 따라 다른 상품을 가리키는 주재료형 메뉴를 탐지해 재분류하는 것도 포함한다. '메뉴명 엔티티 리졸루션', '상품명 클러스터링', '메뉴 온톨로지 구축', '동일 메뉴 묶어줘' 같은 초기 실행 요청뿐 아니라, 후속 작업 — '이터레이션 재실행', '다시 돌려줘', '블로킹만 다시', '유사도만 다시', '클러스터링만 다시', '정제 룰 보완', '사전 보완', '온톨로지 재구성', '골드셋 확장', '정밀도 재현율 확인', '주재료형 메뉴 재분류', '노이즈 규칙 찾아줘', '속성 분류 규칙 발굴', '수식어 후보 뽑아줘', '클러스터 보고 규칙 보완' — 요청에도 반드시 이 스킬을 사용한다."
---

# Menu Entity Resolution Orchestrator

네이버 메뉴 수집 하네스가 만든 `data/naver_menu_dataset.csv`(또는 사용자가 지정한 다른 CSV)의 원시상품명을 표기 차이와 무관하게 같은 엔티티로 묶고, 그 결과를 3단계 온톨로지로 구조화하는 8인 에이전트 팀을 조율한다.

## 실행 모드: 에이전트 팀 (파이프라인 + 감독자 하이브리드)

정규화→블로킹→유사도→클러스터링은 순차 의존(파이프라인)이지만, 품질이 목표에 못 미치면 Evaluator가 원인을 진단해 특정 단계로 되돌리는 동적 재작업 위임이 반복된다 — 이는 감독자 패턴의 공유 작업 목록과 자연스럽게 맞는다. 또한 Dictionary Curator/Ontology Builder는 매 이터레이션 다른 팀원의 발견(OOV 토큰, 속성 갭)을 실시간으로 받아 사전·스키마를 넓혀야 하므로 팀원 간 직접 통신이 품질에 직결된다. 따라서 서브 에이전트가 아닌 에이전트 팀을 사용한다.

## 최종 산출물 (3종 고정)

| # | 산출물 | 경로 |
|---|--------|------|
| ① | 엔티티 클러스터 매핑 | `data/entity_resolution/entity_clusters.csv` |
| ② | 정규화/정제 룰 (사전 2종 + 룰셋 문서) | `data/entity_resolution/normalization_rules/{foreign_word_dict.json, abbreviation_dict.json, ruleset.md}` |
| ③ | 온톨로지 (3단계 트리 + 속성 스키마) | `data/entity_resolution/product_ontology.json` |

모든 에이전트의 작업은 이 3가지 산출물 중 하나 이상을 만들거나 개선하는 데 수렴해야 한다.

## 에이전트 구성

| 팀원 | 에이전트 타입 | 역할 | 스킬 | 산출물 기여 |
|------|-------------|------|------|------|
| dict-curator | dict-curator | 외래어·축약어 사전 구축/확장 | dict-curation | ② |
| ontology-builder | menu-ontology-builder | 속성 스키마 선구축 + 3단계 트리 구축 | menu-ontology-build | ③ |
| normalizer | menu-normalizer | 정규화 실행 + base_name/속성 분리 + 룰셋 문서화 | menu-er-pipeline | ② |
| blocker | menu-blocker | 블로킹 키 설계, 후보쌍 생성, 블록 재분할 | menu-er-pipeline | ①(중간) |
| scorer | menu-scorer | 유사도 앙상블 스코어링 | menu-er-pipeline | ①(중간) |
| clusterer | menu-clusterer | 클러스터링 → 최종 엔티티 그룹 | menu-er-pipeline | ① |
| rule-miner | menu-rule-miner | 정규명 코퍼스에서 노이즈·속성 분류 규칙 후보 발굴 + 파급 시뮬레이션 | menu-rule-mining | ②③(후보 제공) |
| evaluator | menu-er-evaluator | 품질 평가, 골드셋 구축, 재작업 위임, 지표 기록, 오케스트레이터 겸임 | menu-er-evaluate | 전체 검증 |

## 워크플로우

### Phase 0: 컨텍스트 확인 (초기/후속/부분 재실행 판별)

1. `data/entity_resolution/` 존재 여부와 `_workspace/entity_resolution/metrics_log.csv` 존재 여부를 확인한다.
2. 사용자 요청을 분류한다:
   - **초기 실행** — 산출물 없음, 또는 사용자가 "새로 처음부터" 명시
   - **이터레이션 재실행** — 기존 산출물 있음 + "다시 돌려줘/재실행" → 마지막 이터레이션의 진단(metrics_log.csv notes, Evaluator의 마지막 위임 내역)을 이어서 Phase 3부터 재개
   - **특정 단계만 재실행** — "블로킹만 다시", "유사도 가중치 조정", "클러스터링 threshold 조정" 등 → 팀을 새로 만들되(또는 재사용), 해당 단계 담당자에게만 작업 배정. 이전 단계 산출물은 `_workspace/entity_resolution/`에서 그대로 Read해 재사용하고, 요청된 단계부터 하류만 재실행
   - **주재료형 메뉴 재분류** — "차돌박이 같은 거 재분류해줘", "업종별로 다시 나눠줘" 등 → evaluator(교차-업종 탐지) → ontology-builder(진위 판단 + `context_dependent_items` 등록) → clusterer(`reclassify_flagged.py` 실행) → ontology-builder(트리 재배치) 순서로만 재호출, 정규화/블로킹/유사도는 재실행하지 않는다
   - **사전/온톨로지 보완** — "정제 룰 보완", "사전 보완", "온톨로지 재구성" → dict-curator 또는 ontology-builder만 호출. 두 산출물 모두 Normalizer 입력이므로, 변경이 있었다면 Normalizer 재실행 필요 여부를 해당 팀원이 판단해 리더에게 보고
   - **규칙 후보 발굴** — "노이즈 규칙 찾아줘", "속성 분류 규칙 발굴", "클러스터 보고 규칙 보완", 사용자가 클러스터링 결과를 리뷰하며 "이건 빼야 할 것 같다"는 피드백을 반복해서 줄 때 → rule-miner만 호출해 후보 목록을 뽑고, 축의 주인(ontology-builder/dict-curator)이 채택 여부를 판단한 뒤 normalizer 재실행
   - **골드셋 확장/지표 확인** — "골드셋 확장", "정밀도 재현율 확인" → evaluator만 호출, `gold_sample.py --exclude-ids`로 기존 골드셋과 중복 없이 확장
   - **새 입력 데이터** — 사용자가 다른 CSV 경로를 지정하거나 naver-menu-harness가 새로 데이터를 추가한 경우 → 기존 `_workspace/entity_resolution/`를 `_workspace/entity_resolution_{YYYYMMDD_HHMMSS}/`로 이동 후 새로 생성, 초기 실행으로 진행
3. 부분 재실행 시 담당 팀원에게 "이전 산출물 경로 + 무엇이 바뀌길 기대하는지"를 프롬프트에 명시한다.

### Phase 1: 준비

1. 입력 CSV를 확인한다. 기본 경로는 `data/naver_menu_dataset.csv`. **이 파일이 없으면**(예: naver-menu-harness가 robots.txt 제약으로 아직 실행되지 않은 상태) `.claude/skills/menu-entity-resolution/assets/sample_naver_menu_dataset.csv`(30행 합성 샘플, 표기 변형 사례 포함)를 입력으로 사용하고, **이것이 합성 테스트 데이터이며 실제 데이터가 아니라는 점을 사용자에게 명확히 알린다.** 실제 데이터가 준비되면 "새 입력 데이터"로 재실행해야 함을 안내한다.
2. `_workspace/entity_resolution/`를 생성한다(초기 실행 시, 또는 새 실행에서 기존 것을 이동한 직후). `data/entity_resolution/normalization_rules/`도 없으면 생성한다.
3. `_workspace/entity_resolution/00_input_scope.md`에 입력 경로(또는 샘플 데이터 사용 여부), 이번 실행 분류(초기/후속/부분), 목표 이터레이션 수(기본 3, 사용자가 다르게 요청하면 반영)를 기록한다.

### Phase 2: 팀 구성

```
TeamCreate(
  team_name: "menu-er-team",
  members: [
    { name: "dict-curator", agent_type: "dict-curator", model: "opus", prompt: "..." },
    { name: "ontology-builder", agent_type: "menu-ontology-builder", model: "opus", prompt: "..." },
    { name: "normalizer", agent_type: "menu-normalizer", model: "opus", prompt: "..." },
    { name: "blocker", agent_type: "menu-blocker", model: "opus", prompt: "..." },
    { name: "scorer", agent_type: "menu-scorer", model: "opus", prompt: "..." },
    { name: "clusterer", agent_type: "menu-clusterer", model: "opus", prompt: "..." },
    { name: "rule-miner", agent_type: "menu-rule-miner", model: "opus", prompt: "정규명 코퍼스에서 노이즈·속성 규칙 후보를 발굴한다. 제안만 하고 적용하지 않는다." },
    { name: "evaluator", agent_type: "menu-er-evaluator", model: "opus", prompt: "이 팀의 평가자 겸 감독자. 매 이터레이션 산출물 3종을 검토하고 재작업을 위임한다." }
  ]
)
```

작업 등록(이터레이션 1, 의존관계 명시):
```
TaskCreate(tasks: [
  { title: "속성 스키마 최소 시드", assignee: "ontology-builder" },
  { title: "외래어/축약어 사전 최소 시드", assignee: "dict-curator" },
  { title: "정규화 실행", assignee: "normalizer", depends_on: ["속성 스키마 최소 시드", "외래어/축약어 사전 최소 시드"] },
  { title: "블로킹 후보쌍 생성", assignee: "blocker", depends_on: ["정규화 실행"] },
  { title: "유사도 스코어링", assignee: "scorer", depends_on: ["블로킹 후보쌍 생성"] },
  { title: "클러스터링", assignee: "clusterer", depends_on: ["유사도 스코어링"] },
  { title: "규칙 후보 발굴", assignee: "rule-miner", depends_on: ["클러스터링"] },
  { title: "온톨로지 트리 구축", assignee: "ontology-builder", depends_on: ["클러스터링"] },
  { title: "이터레이션 1 평가 + 골드셋 구축 + 교차-업종 탐지", assignee: "evaluator", depends_on: ["클러스터링", "온톨로지 트리 구축"] }
])
```

> 이터레이션 1에는 보통 `context_dependent_items`가 비어있어 재분류 작업이 없다. 이터레이션 1의 evaluator가 교차-업종 후보를 찾으면, 이터레이션 2의 태스크 목록에 "맥락 의존 품목 판단"(ontology-builder) → "플래그 재분류 실행"(clusterer, depends_on 위 작업) → "온톨로지 트리 재배치"(ontology-builder, depends_on 재분류)를 추가한다.

> 사전 시드와 속성 스키마 시드는 서로 독립이라 병렬 진행 가능. 이후 단계부터는 순수 파이프라인이다.

### Phase 3: 이터레이션 순회 (팀원 자체 조율)

**실행 방식:** 팀원들이 자체 조율. 리더는 이터레이션 경계를 모니터링한다.

1. 이터레이션 1이 Phase 2의 태스크 순서대로 진행된다. 각 팀원은 상류 팀원의 완료 알림(SendMessage)을 받으면 즉시 착수한다.
2. evaluator가 이터레이션 평가를 마치면, `menu-er-evaluate` 스킬의 재작업 위임 결정 트리에 따라 **해당 팀원에게만** SendMessage로 다음 이터레이션 작업을 요청한다 — 예: "블로킹 키를 sorted-neighborhood로 바꿔 재실행" 을 blocker에게만, 나머지 팀원은 대기.
3. 재작업을 받은 팀원은 완료 후 **그 하류 단계만** 순서대로 재실행되도록 다음 팀원에게 알린다(예: blocker 재실행 → scorer, clusterer도 자동으로 하류 재실행 필요, evaluator가 위임 시 이를 명시).
4. 리더는 매 이터레이션 종료 시(evaluator가 `metrics_log.csv`에 기록한 직후) TaskGet으로 진행률을 확인하고, 아래 종료 조건 중 하나를 만족하면 반복을 멈춘다:
   - `_workspace/entity_resolution/00_input_scope.md`에 기록된 목표 이터레이션 수 도달
   - evaluator가 2회 연속 "지표 개선 없음"으로 판단
   - evaluator가 골드셋 대비 precision_est/recall_est가 모두 사용자가 원하는 수준(기본 판단 기준: 0.85 이상)에 도달했다고 보고
   - 사용자가 중간에 중단을 요청
5. 종료 조건에 도달하지 않았고 리더가 자동으로 다음 이터레이션을 계속 진행해도 되는 상황이면(비용/시간 제약 신호가 없으면) Phase 3을 반복한다. 그렇지 않으면 사용자에게 "N 이터레이션 완료, 계속할지" 확인한다.

**산출물 저장 경로:**

| 팀원 | 경로 |
|------|------|
| dict-curator | `data/entity_resolution/normalization_rules/{foreign_word_dict.json,abbreviation_dict.json}` |
| ontology-builder | `data/entity_resolution/product_ontology.json` |
| normalizer | `_workspace/entity_resolution/{iter}_normalized.csv`, `_workspace/entity_resolution/{iter}_oov_report.csv`, `data/entity_resolution/normalization_rules/ruleset.md` |
| blocker | `_workspace/entity_resolution/{iter}_candidate_pairs.csv`, `_workspace/entity_resolution/{iter}_block_stats.csv` |
| scorer | `_workspace/entity_resolution/{iter}_scored_pairs.csv`, `_workspace/entity_resolution/similarity_weights.json` |
| rule-miner | `_workspace/entity_resolution/{iter}_rule_candidates.csv` |
| clusterer | `data/entity_resolution/entity_clusters.csv`(매 이터레이션 덮어씀, 재분류 반영), `_workspace/entity_resolution/{iter}_cluster_stats.csv`, `_workspace/entity_resolution/{iter}_reclassification_report.csv`(재분류 실행 시) |
| evaluator | `_workspace/entity_resolution/gold_pairs.csv`(누적), `_workspace/entity_resolution/metrics_log.csv`(누적), `_workspace/entity_resolution/{iter}_gold_candidates.csv`, `_workspace/entity_resolution/{iter}_cross_category_candidates.csv` |

### Phase 4: 통합 및 보고

1. 마지막 이터레이션의 evaluator 평가 완료를 TaskGet으로 확인한다.
2. 3종 산출물이 모두 최신 상태인지(파일 존재 + 마지막 수정이 마지막 이터레이션 이후인지) 확인한다.
3. `_workspace/entity_resolution/metrics_log.csv` 전체를 Read해 이터레이션 간 추세(클러스터 수 안정화, precision/recall 상승 여부)를 요약한다.
4. 사용자에게 보고: 총 이터레이션 수, 최종 클러스터 수/평균 크기, 사전 항목 수(외래어/축약어), 온톨로지 노드 수/속성 커버리지, 골드셋 크기와 정밀도·재현율 근사치, 3종 산출물 경로.

### Phase 5: 정리

1. 팀원들에게 종료 요청(SendMessage)
2. `TeamDelete`로 팀 정리
3. `_workspace/entity_resolution/` 보존 (다음 이터레이션 재실행/부분 재실행의 입력으로 재사용)
4. 사용자에게 후속 옵션 안내: "이터레이션 재실행", "블로킹/유사도/클러스터링만 다시", "사전·온톨로지 보완", "골드셋 확장"이 모두 이 스킬로 처리됨을 알린다.
5. **실행 후 피드백 요청** — 결과 품질, 팀 구성, 워크플로우 개선점을 묻는다. 피드백이 있으면 해당 스킬/에이전트를 수정하고 CLAUDE.md 변경 이력에 기록한다.

## 데이터 흐름

```
data/naver_menu_dataset.csv (없으면 assets/sample_naver_menu_dataset.csv)
        │
        ▼
[dict-curator] 사전 시드 ──┐
[ontology-builder] 속성스키마 시드 ──┤
                                    ▼
                            [normalizer] ──oov_report──→ [dict-curator] (재작업 루프)
                                    │                  └──새 속성 요청──→ [ontology-builder]
                                    ▼
                            [blocker] ──block_stats──→ (과대 블록 자체 재분할)
                                    ▼
                            [scorer] ──weights.json──→ (evaluator 요청 시 가중치 조정)
                                    ▼
                            [clusterer] ──threshold──→ (evaluator 요청 시 조정)
                                    │  (context_dependent_items 있으면 reclassify_flagged.py로 재분류)
                                    ▼
                        data/entity_resolution/entity_clusters.csv (산출물①)
                                    │
                                    ├──→ [rule-miner] 정규명 코퍼스 분석
                                    │        ├──attribute/item_core/protected 후보──→ [ontology-builder]
                                    │        ├──표기 변형 후보──→ [dict-curator]
                                    │        └──wiring_gap(어휘는 있는데 미동작)──→ [normalizer]
                                    ▼
                            [ontology-builder] 트리 구축 → product_ontology.json (산출물③)
                                    │
                                    ▼
                            [evaluator] 3종 산출물 평가 + 골드셋 + 교차-업종 탐지 + metrics_log.csv
                                    │
                                    ├──재작업 위임(SendMessage)──→ 원인 팀원에게
                                    └──교차-업종 후보──→ [ontology-builder] 진위 판단 → context_dependent_items 등록
                                                              └──재분류 요청──→ [clusterer] (다음 이터레이션에 반영)
```

## 에러 핸들링

| 상황 | 전략 |
|------|------|
| 입력 CSV 자체가 없고 샘플 데이터도 못 찾음 | 사용자에게 입력 경로를 확인받는다 — 진행 중단 |
| 특정 팀원 1명 실패/중지 | 리더가 감지 → SendMessage로 상태 확인 → 재시작. 하류 팀원은 해당 산출물 없이는 진행 불가하므로 대기 |
| 사전/온톨로지 시드가 비어있어 normalizer가 시작 못 함 | dict-curator/ontology-builder에게 최소 시드부터라도 즉시 넘기도록 요청(완벽을 기다리지 않음) |
| 블록 크기가 과도해 후보쌍이 폭발적으로 증가(예: 전체 행의 상당수가 한 블록) | blocker가 스스로 감지해 재분할, 그래도 과도하면 evaluator에게 보고 후 블로킹 키 전략 자체를 바꿈 |
| 골드셋 판정이 애매해 evaluator가 확신 못 함 | `confidence: low`로 잠정 등록하고 다음 이터레이션에서 더 많은 맥락(같은 매장의 다른 메뉴 등)으로 재검토 |
| 교차-업종으로 플래그했는데 실제로는 업종 태그 노이즈였음(재분류해보니 사실상 같은 상품) | `reclassify_flagged.py`의 리포트에서 발견 시 ontology-builder가 `context_dependent_items`에서 제거하고 트리를 원상복구 |
| 이터레이션을 반복해도 지표가 개선되지 않음(2회 연속) | 같은 유형의 위임을 반복하지 않고 사용자에게 보고, 방향 전환 제안(예: 가중치 재설계, 임계값 탐색 범위 확대, 블로킹 키 전면 교체) |

## 테스트 시나리오

### 정상 흐름 (초기 실행, 샘플 데이터)
1. 사용자가 "메뉴명 엔티티 리졸루션 해줘" 요청
2. Phase 0에서 산출물 없음 → 초기 실행
3. Phase 1에서 `data/naver_menu_dataset.csv` 부재 확인 → 샘플 데이터 사용을 사용자에게 안내
4. Phase 2에서 7인 팀 구성 + 의존관계 있는 태스크 등록
5. Phase 3에서 dict-curator/ontology-builder 시드 → normalizer → blocker → scorer → clusterer → ontology-builder 트리 → evaluator 평가, 이터레이션 2~3회 반복하며 threshold/가중치 조정
6. Phase 4에서 3종 산출물 경로와 지표 추세 보고
7. Phase 5에서 팀 정리, 후속 옵션 안내

### 에러 흐름
1. Phase 3 이터레이션 2에서 evaluator가 "물냉면"과 "물냉면(곱빼기)"가 계속 다른 클러스터로 남는 것을 발견
2. 원인 진단: 정규화 시점에 "곱빼기"가 속성 스키마에 없어 base_name에 그대로 남아 유사도 저하 → ontology-builder(스키마 확장)와 normalizer(재정규화) 둘 다에게 위임
3. ontology-builder가 attribute_schema에 "양" 유형(곱빼기/보통) 추가, normalizer에게 알림
4. normalizer 재정규화 → blocker/scorer/clusterer 하류 재실행
5. evaluator가 이터레이션 3 재평가, metrics_log.csv에 개선 여부 기록

### 후속 흐름 (특정 단계만 재실행 예시)
1. 사용자가 "블로킹만 sorted-neighborhood로 다시 해줘" 요청
2. Phase 0에서 기존 산출물 확인 → 특정 단계 재실행으로 분류
3. blocker에게 `--key-mode sorted-neighborhood`로 재실행 요청, 이전 normalized.csv는 그대로 재사용
4. blocker 완료 후 scorer, clusterer가 자동으로 하류 재실행(evaluator가 이 연쇄를 조율)
5. evaluator가 재평가, 변경 전후 클러스터 수/precision 차이를 사용자에게 보고

### 후속 흐름 (주재료형 메뉴 재분류 예시 — 차돌박이 패턴)
1. Phase 3 이터레이션 2에서 evaluator가 `detect_cross_category_clusters.py`로 "차돌박이" 클러스터가 "마라탕>재료"(3건)와 "육류>구이"(2건)로 갈려 있는 것을 발견해 `_workspace/entity_resolution/2_cross_category_candidates.csv`에 기록
2. ontology-builder에게 후보 목록 전달 — 단순 위임이 아니라 "직접 판단하지 말고 후보만 넘긴다"는 원칙에 따라 재분류 여부는 요청하지 않음
3. ontology-builder가 두 업종의 판매 형태(재료 vs 완성 메뉴)가 실제로 다르다고 판단, `product_ontology.json`의 `context_dependent_items`에 "차돌박이" 등록(confidence: high) 후 clusterer에게 재분류 요청
4. clusterer가 `reclassify_flagged.py` 실행 → `c00xx` 클러스터가 `c00xx-1`(마라탕 재료), `c00xx-2`(육류 구이)로 분리된 `entity_clusters.csv` 갱신, ontology-builder에게 완료 알림
5. ontology-builder가 Phase B를 재실행해 두 sub-cluster를 각각 "마라탕>재료>차돌박이", "육류>구이>차돌박이구이" 노드에 배치하고 `notes`로 서로 연결
6. evaluator가 재평가, `metrics_log.csv`에 "교차-업종 재분류 1건(차돌박이) 반영"을 notes로 기록
