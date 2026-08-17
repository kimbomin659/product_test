---
name: menu-ontology-build
description: "메뉴명 클러스터로부터 대분류>중분류>품목 3단계 온톨로지 트리와 품목별 속성 스키마를 구축·확장하는 절차. '온톨로지 구축', '온톨로지 재구성', '카테고리 트리 만들어줘', '속성 스키마 추가', '품목 분류 점검', '주재료형 메뉴 재분류', '차돌박이 같은 맥락 의존 품목 처리' 요청 시 사용한다. 산출물③을 만드는 유일한 절차다."
---

# Menu Ontology Build — 3단계 카테고리 트리 + 속성 스키마 구축 절차

산출물③(온톨로지)은 세 부분으로 구성된다: **(a) 속성 스키마**(attribute_schema — 온도/사이즈/맵기 등 수식어 유형과 값 목록), **(b) 3단계 트리**(대분류>중분류>품목), **(c) 맥락 의존 품목 플래그**(context_dependent_items — "차돌박이"처럼 표기는 같지만 업종 맥락에 따라 다른 상품을 가리키는 품목 목록). 이들은 만들어지는 시점이 다르다 — 속성 스키마는 Normalizer가 정규화를 시작하기 *전에* 최소 버전이 필요하고, 트리는 Clusterer가 클러스터를 만든 *후에* 완성되며, 맥락 의존 플래그는 Evaluator의 교차-업종 탐지 결과를 받은 뒤 등록해 Clusterer의 재분류(reclassify_flagged.py)를 다음 이터레이션에 유발한다.

## 파일: `data/entity_resolution/product_ontology.json`

```json
{
  "attribute_schema": {
    "온도": {"values": ["ICE", "HOT"]},
    "사이즈": {"values": ["S", "M", "L"]},
    "맵기": {"values": ["순한맛", "보통맛", "매운맛"]}
  },
  "tree": {
    "음료": {
      "커피": {
        "아메리카노": {
          "cluster_ids": ["c0001"],
          "applicable_attributes": ["온도", "사이즈"],
          "observed_values": {"온도": ["ICE", "HOT"]}
        }
      }
    },
    "한식": {
      "찌개": {
        "부대찌개": {
          "cluster_ids": ["c0004"],
          "applicable_attributes": [],
          "observed_values": {}
        }
      }
    },
    "마라탕": {
      "재료": {
        "차돌박이": {
          "cluster_ids": ["c0001-1"],
          "applicable_attributes": [],
          "observed_values": {},
          "notes": "맥락 의존 품목 — 육류>구이의 '차돌박이구이'와 같은 원재료지만 판매 형태가 달라 별개 품목으로 분리됨"
        }
      }
    },
    "육류": {
      "구이": {
        "차돌박이구이": {
          "cluster_ids": ["c0001-2"],
          "applicable_attributes": [],
          "observed_values": {},
          "notes": "맥락 의존 품목 — 마라탕>재료의 '차돌박이'와 같은 원재료지만 판매 형태가 달라 별개 품목으로 분리됨"
        }
      }
    }
  },
  "context_dependent_items": {
    "차돌박이": {
      "reason": "재료(마라탕 토핑)와 완성 메뉴(구이)로 업종 맥락에 따라 판매 형태가 달라짐",
      "split_key": "category_major",
      "confidence": "high",
      "flagged_by": "evaluator_iter2",
      "flagged_at": "2026-08-18"
    }
  }
}
```

트리는 `대분류 → 중분류 → 품목` 3단계 딕셔너리이며, 품목 노드가 `cluster_ids`(entity_clusters.csv의 cluster_id 목록, 보통 1개지만 동의어 클러스터가 나중에 병합되면 여러 개일 수 있음), `applicable_attributes`(이 품목에 실제로 적용 가능한 속성 유형), `observed_values`(원본 데이터에서 실제로 관측된 값), 선택적으로 `notes`(맥락 의존 품목처럼 사람이 알아야 할 배경)를 가진다.

`context_dependent_items`는 `menu-er-pipeline` 스킬의 `reclassify_flagged.py`가 읽는 최상위 필드다 — 여기 등록된 품목명과 `normalized_base_name`이 일치하는 클러스터만 업종 대분류 기준으로 재분류 대상이 된다. 등록되지 않은 품목은 절대 자동으로 쪼개지지 않는다(업종 태그 노이즈로 인한 불필요한 과분할을 막기 위함).

## Phase A: 속성 스키마 최소 버전 선구축 (Normalizer 실행 전)

1. 입력 CSV의 `업종` 컬럼(예: `한식>찌개`, `카페>커피`)과 원시상품명을 훑어 흔한 수식어 패턴(ICE/HOT, S/M/L/R, 맵기, 곱빼기/양 등)을 도메인 상식으로 최소 세팅한다. 완벽할 필요 없음 — 이터레이션마다 확장된다.
2. `attribute_schema`만 채운 `product_ontology.json`을 만들어(`tree`는 빈 객체 `{}`) Normalizer에게 준비 완료를 알린다.
3. Normalizer가 OOV 리포트나 잔여 유사도 저하 패턴(예: "물냉면" vs "물냉면 곱빼기"처럼 특정 수식어가 base_name에 계속 섞여 클러스터링을 방해)을 보고하면, 새 속성 유형/값을 `attribute_schema`에 추가하고 `rule_version`이 아니라 온톨로지 자체의 버전을 올린다(파일 내 최상위에 `"ontology_version"` 필드를 두고 관리).

## Phase B: 트리 구축 (Clusterer의 재분류까지 끝난 후)

Clusterer가 일반 클러스터링을 마친 뒤 `context_dependent_items`가 있으면 `reclassify_flagged.py`로 재분류까지 완료한 `entity_clusters.csv`를 입력으로 받는다 — 재분류 전 파일로 트리를 구축하면 "차돌박이"류가 한 품목으로 잘못 합쳐진다.

1. `data/entity_resolution/entity_clusters.csv`(cluster_id, normalized_base_name, category)를 읽는다. `category` 컬럼(원본 CSV의 업종, 예: `한식>찌개`)을 대분류/중분류의 1차 시드로 사용한다 — `>` 앞부분을 대분류, 뒷부분을 중분류 후보로 삼되, 클러스터 내 메뉴 성격과 맞지 않으면(예: 업종 태그가 부정확하거나 너무 뭉뚱그려져 있으면) 직접 재배치한다. 업종 태그는 시드일 뿐 절대 기준이 아니다.
2. 각 클러스터의 대표 base_name(`cluster_stats.csv`의 `representative_base_name`)을 품목명으로 사용한다.
3. 클러스터 내 각 행의 `attributes_json`을 모아 해당 품목의 `observed_values`를 채우고, `applicable_attributes`는 `observed_values`에 등장한 속성 유형의 합집합으로 채운다.
4. `cluster_id`가 `{원본}-{n}` 형태(재분류된 sub-cluster)면 각각을 별도 품목으로 배치하고, `notes`에 어떤 맥락 의존 품목에서 갈라졌는지 남긴다(위 예시 참조) — 사람이 온톨로지를 훑을 때 "차돌박이"와 "차돌박이구이"가 왜 따로 있는지 알 수 있게 한다.
5. 자체 점검 후 저장한다.

## Phase C: 맥락 의존 품목 플래그 관리

Evaluator가 `detect_cross_category_clusters.py`로 찾은 교차-업종 후보(`_workspace/entity_resolution/{iter}_cross_category_candidates.csv`)를 받으면 판단한다:

1. **진짜 맥락 의존 상품인지 확인**한다 — 대표 base_name과 각 대분류에서의 쓰임을 보고, 서로 다른 상품(다른 가격대/판매 단위/역할)인지 아니면 단순히 업종 태그가 부정확하게 찍힌 것뿐인지 구분한다. 후자면 플래그하지 않는다(과분할 방지).
2. 진짜라고 판단되면 `context_dependent_items`에 등록하고(`reason`, `split_key`, `confidence`, `flagged_by`, `flagged_at` 채움), Clusterer에게 "재분류 실행" 요청을 SendMessage로 보낸다.
3. Clusterer가 `reclassify_flagged.py` 실행을 완료하면, 이 파일의 Phase B를 다시 수행해 새로 생긴 sub-cluster들을 올바른 대분류/중분류 아래 배치한다.
4. `confidence`가 `low`(애매한 경우)면 트리에는 일단 하나의 품목으로 유지하고 다음 이터레이션에서 데이터가 더 쌓인 뒤 재검토한다 — 애매한 상태에서 성급하게 쪼개지 않는다.

## 자체 점검 (매 이터레이션 필수)

- **노드 중복**: 같은 품목명이 서로 다른 중분류 아래 중복 등록되어 있지 않은지 확인한다(동철이의어가 아니라 같은 클러스터가 실수로 두 곳에 배치된 경우를 찾는다 — cluster_id 기준으로 검사하면 쉽다).
- **분류 불일치**: 품목이 속한 중분류가 대분류와 의미상 맞는지(예: "냉면"이 "중식" 아래 들어가 있으면 오류) 훑는다.
- **속성 누락**: `observed_values`에 값이 있는데 `applicable_attributes`에는 없는 속성 유형이 있으면 채운다. 반대로 `attribute_schema`에는 있는데 어떤 품목에도 `observed_values`로 한 번도 관측되지 않은 속성값은 그대로 두되(다른 품목에서 나중에 나올 수 있음) 이상 patttern이면(예: 오타로 등록된 값) 삭제 후보로 기록한다.
- **속성 커버리지 지표**: `attribute_coverage` = (attributes_json이 비어있지 않은 원본 행 수) / (원본 행 중 속성을 가질 것으로 기대되는 행 수, 즉 attribute_schema 값에 해당하는 토큰을 포함했던 행 수). 이 값을 계산해 Evaluator에게 보고하면 `_workspace/entity_resolution/metrics_log.csv`의 `attribute_coverage`에 기록된다.

## 재작업 트리거 대응

Evaluator가 "온톨로지 재구성" 또는 "속성 누락"으로 재작업을 위임하면: Phase A(스키마 누락)와 Phase B(트리 오분류) 중 어느 쪽이 원인인지 먼저 확인한다. 스키마 문제면 Normalizer 재실행이 뒤따라야 하므로 갱신 사실을 Normalizer에게도 SendMessage로 알린다. 트리 문제면 Phase B만 다시 수행하고 클러스터링 재실행은 필요 없다. "주재료형 메뉴 재분류"/"맥락 의존 품목" 요청이면 Phase C부터 시작한다 — Clusterer의 재분류 실행이 끝나야 Phase B를 다시 돌 수 있음을 명심한다.
