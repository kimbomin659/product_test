---
name: dict-curation
description: "메뉴명 정규화용 외래어 사전·축약어 사전을 구축·확장하는 절차. '외래어 사전 추가', '축약어 사전 보완', '동의어/줄임말 등록', 'OOV 토큰 처리', '정제 룰 보완' 요청 시 사용한다. 산출물②(정규화/정제 룰)의 핵심 구성 요소를 관리하며, Evaluator의 피드백을 받아 매 이터레이션 살아있는 자산으로 갱신하는 것이 핵심이다."
---

# Dictionary Curation — 외래어·축약어 사전 관리 절차

두 사전은 한 번 만들고 끝나는 산출물이 아니라, 이터레이션마다 Normalizer의 OOV 리포트와 Evaluator의 진단을 받아 계속 커지는 살아있는 자산이다. 사전 항목이 늘수록 Normalizer의 정규화 커버리지가 올라가고, 커버리지가 곧 산출물②의 품질이다.

## 파일 위치와 스키마

`data/entity_resolution/normalization_rules/foreign_word_dict.json`:
```json
{
  "version": "v2",
  "entries": [
    {"canonical": "ICE", "variants": ["아이스", "ice", "Ice"], "attribute_type": "온도", "notes": "온도 수식어"},
    {"canonical": "주스", "variants": ["쥬스", "juice", "Juice"], "attribute_type": null, "notes": ""}
  ]
}
```
- `canonical`: 표준형. `variants`: 매핑되는 모든 표기(대소문자는 매칭 시 무시되므로 원어 표기 하나만 등록해도 충분하지만, 명시적으로 남겨 감사 추적을 쉽게 한다).
- `attribute_type`: 이 표준형이 온톨로지 설계자의 속성 스키마상 수식어(예: 온도, 사이즈)라면 그 속성 유형명을 적는다. 수식어가 아닌 일반 명사(예: "주스")면 `null`.

`data/entity_resolution/normalization_rules/abbreviation_dict.json`:
```json
{
  "version": "v2",
  "entries": [
    {"abbr": "아아", "full": "아이스 아메리카노", "confidence": "high"},
    {"abbr": "부찌", "full": "부대찌개", "confidence": "high"}
  ]
}
```
- `full`은 반드시 **정규화 후 토큰화가 그대로 통하는 형태**로 적는다 — 예를 들어 온도 수식어가 포함된 축약어는 `"아이스아메리카노"`(붙여쓰기)가 아니라 `"아이스 아메리카노"`(띄어쓰기)로 적어야 `normalize.py`가 "아이스"를 별도 토큰으로 인식해 외래어 사전과 속성 분리를 적용할 수 있다. 붙여쓰기로 등록하면 전체가 하나의 토큰이 되어 속성 분리가 되지 않는다.
- `confidence`: `high`(사용자/지역 공통 통용어) / `medium`(특정 업종·지역에서만 확인) / `low`(Evaluator가 문맥상 추정, 추가 확인 필요). Evaluator가 골드셋 판정 중 저확신 항목을 발견하면 `low`로 등록하고, 다음 이터레이션에서 실제 출현 빈도가 확인되면 confidence를 올린다.

## 확장 절차 (매 이터레이션)

1. Normalizer가 넘긴 `_workspace/{iter}_oov_report.csv`(토큰, 빈도, 예시 원문)를 빈도순으로 검토한다.
2. 각 OOV 토큰에 대해 판단한다:
   - 외래어/한글 표기 변형이면 → `foreign_word_dict.json`에 항목 추가(기존 canonical의 variants에 추가하거나 새 canonical 생성)
   - 줄임말/구어체 축약이면 → `abbreviation_dict.json`에 추가
   - 사전 대상이 아닌 순수 신규 메뉴명 고유어(예: 브랜드명)면 → 사전에 넣지 않고 그대로 base_name으로 남긴다(정상 동작)
3. 두 사전 모두 `version`을 올리고, 이번에 추가/수정한 항목 수를 요약해 Evaluator와 Normalizer에게 SendMessage로 알린다.
4. **자체 점검(중복·충돌 방지)**: 추가 전 반드시 기존 `variants`/`abbr` 목록과 정확히 일치하거나 대소문자만 다른 항목이 없는지 확인한다. 같은 표기가 서로 다른 canonical/full로 등록되어 있으면(예: "아아"가 한 줄엔 "아이스 아메리카노", 다른 줄엔 "아이스 아메리카노(톨)"로 중복 등록) 하나로 병합한다.

## Evaluator 피드백 반영

Evaluator가 다음과 같은 신호를 주면 사전 관리자에게 재작업이 위임된 것이다:
- `oov_report.csv`의 미상 토큰 비율(전체 행 대비)이 이전 이터레이션보다 늘었거나 임계치(예: 5%) 이상
- 특정 클러스터가 명백히 같은 메뉴인데 표기 차이로 분리되어 있고, 원인이 사전 미등록으로 확인된 경우(Evaluator가 원인을 "사전 미비"로 명시했을 때만 — 블로킹/유사도 문제와 혼동하지 않는다)
- 골드셋 판정 중 축약어로 보이는 표현이 새로 발견된 경우

재작업 후에는 항상 Normalizer에게 "사전 갱신 완료, 재정규화 요청" 메시지를 보내 다음 이터레이션의 `rule_version`을 올리고 파이프라인이 새 사전으로 재실행되게 한다.

## 시드(최초 구축)

입력 CSV가 준비되면 처음에는 도메인 상식으로 최소 시드를 먼저 만든다(온도: 아이스/ICE, 핫/HOT, 주스/쥬스, 스무디/smoothie 등 흔한 카페·한식 표기 10~20개 내외). 완벽을 기다리지 않고 Normalizer를 먼저 돌려 OOV 리포트를 받는 것이 사전을 빠르게 채우는 가장 효율적인 방법이다 — 처음부터 사전을 완비하려 하지 않는다.
