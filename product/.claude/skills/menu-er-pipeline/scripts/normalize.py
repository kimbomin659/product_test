#!/usr/bin/env python3
"""원시상품명을 정규화하고 base_name/attributes로 분리한다. 외부 의존성 없이 표준 라이브러리만 사용."""
import argparse
import csv
import json
import re
import sys
from collections import Counter

# 마침표와 슬래시도 구분 기호다("황태탕. 찜", "바닐라/헤이즐넛 라떼"). 기호를 없애 양쪽 이름을
# 모두 남기므로 "레몬차/유자차"가 "레몬차"로 뭉개지지 않는다. 단 소수점은 건드리면 안 된다
# ("펩시(1.25L)", "파스타떡볶이(1.5인분)") — 숫자 사이의 점은 제외한다.
PUNCT_RE = re.compile(r"""(?:[·․,/=~_!'*:★☆%"&|\\]|(?<!\d)\.|\.(?!\d))+""")
PAREN_RE = re.compile(r"\(([^)]*)\)")
WS_RE = re.compile(r"\s+")
# 중첩/비대칭 괄호("족발(앞발(대))")는 PAREN_RE가 한 번에 소비하지 못해 짝 잃은 괄호가
# 토큰에 남는다(예: base_name "바베큐마늘족발 ) 앞발(대"). 토큰화 후 잔여 괄호를 제거한다.
STRAY_BRACKET_RE = re.compile(r"[()\[\]{}]")
# 대괄호 안은 상품명이 아니라 홍보·설명 문구다(실측 55행 전부). 소괄호는 사이즈·구성 등 실제
# 정보가 들어가므로 대상이 아니다.
SQUARE_BRACKET_RE = re.compile(r"\[+([^\]]*)\]*")
# 초밥/조각 단위 표기 통일: "12pcs", "12 P", "12pc", "12ps"(오타) -> "12p"
PIECE_UNIT_RE = re.compile(r"(?i)(\d+)\s*(?:pcs|pc|ps|p)\b")
# `+`와 `-`는 상품 구성/구분을 잇는 의미 있는 기호라 제거하지 않지만, 토큰 경계로는 써야 한다.
# "매콤불족 대+막국수"에서 `대`가 붙어버리면 사이즈로 분리되지 않는다. 분리자 자체를 토큰으로
# 남기므로 공백 없이 이어붙이는 base_name은 원문 기호를 그대로 보존한다.
SEPARATOR_SPLIT_RE = re.compile(r"([+\-&])")
# 구성품을 가르는 기호. `-`는 제외한다 — "등뼈김치찜-중"처럼 이름 안의 구분선으로 쓰여 구성이 아니다.
# `,`도 제외한다: 이 데이터셋의 괄호 밖 콤마는 전부 선택지 나열이라("김치,참치,새우 볶음밥",
# "물냉면,비빔 냉면") 구성으로 보면 "김치세트"가 되어버린다.
COMPONENT_SEPARATORS = {"+", "&"}
# 세트 표기 통일: "셋트", "set", "SET" -> "세트". 라틴 문자에 둘러싸인 set(Sunset 등)은 제외한다.
SET_VARIANT_RES = [(re.compile("셋트"), "세트"),
                   (re.compile(r"(?<![A-Za-z])[Ss][Ee][Tt](?![A-Za-z])"), "세트")]
# 세트 변형을 구분하는 알파벳 라벨: 단독 토큰("A." / "B") 또는 '세트'로 끝나는 토큰의 접미사("런치세트A")
SET_LABEL_STANDALONE_RE = re.compile(r"^([A-E])\.?$")
SET_LABEL_SUFFIX_RE = re.compile(r"^(.*세트)([A-E])$")
# 숫자형 세트 라벨("2SET 탕수육+짜장+짬뽕"의 2SET). 앞에 붙어 첫 구성품에 융합되므로 통째로 뗀다.
# "2인세트"는 인분 표기라 매칭되지 않는다(숫자 뒤가 바로 '세트'여야 함).
SET_LABEL_NUMERIC_RE = re.compile(r"^(\d+)세트$")
# 메뉴판 순번 접두("0.탕수육", "1.쭈삼세트"). 구두점 정규화 전에 떼야 한다.
LEADING_INDEX_RE = re.compile(r"^\s*\d{1,2}\s*[.)]\s*")
# 한자·이모지·기타 기호는 상품명이 아니다(辣/辛/大/人/品, 🔥 등).
EXOTIC_CHAR_RE = re.compile(r"""[^가-힣ㄱ-ㆎA-Za-z0-9\s()\[\]{}+\-&/.,·․'"!*:=~_%★☆|\\]""")
# '돈가스 1/2'의 1/2는 사이즈다. 슬래시가 구분 기호로 지워지기 전에 먼저 뗀다.
HALF_SIZE_RE = re.compile(r"(?<!\d)1\s*/\s*2(?!\d)")
# 괄호 안이 라틴 문자만으로 된 경우는 한국어 상품명의 원어 병기다("라구(Ragu)", "치킨로제(Chicken Rose)").
# 동의어이므로 통째로 버린다 — 남기면 같은 상품이 표기 유무로 갈린다.
LATIN_GLOSS_RE = re.compile(r"[A-Za-z][A-Za-z\s.'-]*")
# 가격 표기는 상품명이 아니다("18000원부터주문가능", "1990원").
PRICE_RE = re.compile(r"\d{3,6}\s*원")
# 선물세트 이름에 붙는 연도. 상품명이 아니다.
YEAR_RE = re.compile(r"(?<!\d)(19|20)\d{2}(?!\d)")
# '/'로 나열된 복수 품목. 기호를 지우고 이어붙이면 존재하지 않는 이름이 만들어진다
# ("아메리카노/카페라떼/카푸치노" -> "아메리카노라떼카푸치노").
# 괄호 안이 서술형 문장이면 상품명이 아니라 홍보 문구다("고소하고 달콤한 그 추억",
# "기본적으로 많이 매워요", "양이 많아 부담스럽다면 식사로"). 한국어 종결·연결 어미로 판정한다.
SENTENCE_PAREN_RE = re.compile(r"(요|죠|네요|습니다|입니다|다면|해서|하고|해요|세요|까지|처럼|보다|만든|넣어본|골라먹는|드세요)")
SLASH_CHOICE_RE = re.compile(r"^([^/()\[\]]{2,})(?:/([^/()\[\]]{2,})){1,}$")
# 구성품으로 인정하지 않는 조각: 숫자만이거나 한 글자인 파편("1++한우육회와"의 "1")
MAX_FUSED_PASSES = 3  # 융합 수식어를 반복해서 떼는 최대 횟수
TRIVIAL_COMPONENT_RE = re.compile(r"^[\d\W_]*$|^.$")

# 원시상품명 컬럼명은 수집 경로에 따라 다를 수 있다(합성 샘플: 원시상품명, 실제 naver-menu-harness
# 산출물: 메뉴명). 우선순위대로 시도해 첫 매치를 사용한다.
RAW_NAME_KEYS = ["원시상품명", "메뉴명"]


def get_raw_name(row):
    for key in RAW_NAME_KEYS:
        if key in row and row[key]:
            return row[key], key
    return "", None


def load_dict(path):
    if not path:
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_foreign_lookup(foreign_dict):
    """variants(대소문자 무시) -> canonical 매핑 테이블 생성."""
    lookup = {}
    for entry in foreign_dict.get("entries", []):
        canonical = entry["canonical"]
        for variant in entry.get("variants", []) + [canonical]:
            lookup[variant.strip().lower()] = canonical
    return lookup


def build_substring_canonicalizer(foreign_dict):
    """`match: substring`으로 표시된 사전 항목을 위한 단일 패스 치환기.

    사전에 `돈가스->돈까스`, `까스/가스->카츠`가 등록돼 있어도 토큰 완전일치만 하면
    "치즈돈가스"·"생선가스"처럼 이름 안에 융합된 표기는 잡히지 않는다. 이 항목들만 부분일치를
    허용한다 — 기본은 여전히 완전일치이므로 사전 전체가 위험해지지 않는다.

    **표면형 길이 내림차순 단일 정규식 1패스**가 핵심이다. 순차 치환을 하면 "돈까스"가
    "돈가스->돈까스" 적용 후 "까스->카츠"에 다시 걸려 "돈카츠"가 되는 이중 치환이 난다.
    canonical 자신도 대안에 포함시켜(no-op) 더 짧은 표면형이 그 안쪽을 먹지 못하게 한다.
    """
    mapping = {}
    for entry in foreign_dict.get("entries", []):
        if entry.get("match") != "substring":
            continue
        canonical = entry["canonical"]
        for surface in list(entry.get("variants", [])) + [canonical]:
            mapping.setdefault(surface, canonical)
    if not mapping:
        return None
    alternatives = sorted(mapping, key=len, reverse=True)
    pattern = re.compile("|".join(re.escape(a) for a in alternatives))
    return lambda text: pattern.sub(lambda m: mapping[m.group(0)], text)


def build_abbr_lookup(abbr_dict):
    """{abbr: (full, attributes)}. 별칭이 속성까지 지정할 수 있다.

    "크리미언반+쇼킹핫반"처럼 매장 고유 표기는 상품명(반반치킨)과 변형(맛)을 동시에 담고 있어,
    이름만 바꿔서는 정보가 사라진다. entries의 attributes를 그대로 병합한다.
    """
    return {e["abbr"].strip(): (e["full"], e.get("attributes") or {})
            for e in abbr_dict.get("entries", [])}


def build_base_scoped_lookup(ontology):
    """{표면형: {허용 base_name: (attr_type, 값)}} — 베이스별 화이트리스트.

    맛처럼 전역으로 풀면 과병합이 나는 축("불족발"->"족발", "레몬에이드"->"에이드")을 위해,
    어떤 베이스에서 어떤 수식어가 옵션인지 건별로 등록한다.
    """
    scoped = {}
    for attr_type, spec in ontology.get("attribute_schema", {}).items():
        for base, forms in (spec.get("base_scoped_forms") or {}).items():
            for surface, value in forms.items():
                scoped.setdefault(surface, {})[base] = (attr_type, value)
    return scoped


def build_attribute_value_lookup(ontology):
    """토큰(표면형 또는 정준값) -> (attribute_type, 정준값) 매핑.

    ontology-builder의 attribute_schema는 canonical 값(values)뿐 아니라 실제 원문 표기
    (surface_forms, 예: "소"->"S", "아이스"->"ICE")도 함께 제공한다. dict-curator가 고른
    foreign_word_dict의 canonical 표기가 ontology의 값 표기와 다를 수 있으므로(예:
    dict-curator는 "소"를 canonical로, ontology는 "S"를 canonical 값으로 선택하는 경우)
    두 표기 체계 중 어느 쪽으로 정규화되어 오더라도 속성으로 인식되도록 values와
    surface_forms 키를 모두 조회 테이블에 등록한다. 공백이 포함된 다단어 표면형
    (예: "Only Ice")은 토큰 단위 매칭 범위 밖이라 등록하지 않는다 — 이터레이션 2 개선 항목.
    """
    lookup = {}
    for attr_type, spec in ontology.get("attribute_schema", {}).items():
        # scoped_only 축은 토큰 단계에서도 잡으면 안 된다 — "헤이즐넛 라떼"가 공백으로 갈린
        # 토큰이라 여기서 새면 base_scoped 제한이 무의미해진다.
        if spec.get("scoped_only"):
            continue
        for value in spec.get("values", []):
            lookup[value.strip().lower()] = (attr_type, value)
        for surface, target in spec.get("surface_forms", {}).items():
            if " " in surface.strip():
                continue
            lookup[surface.strip().lower()] = (attr_type, target)
    return lookup


def build_attribute_pattern_list(ontology):
    """정규식 기반 속성(용량/수량/인분) 추출용 [(attr_type, compiled)] 목록.

    `용량`·`수량`은 values/surface_forms가 비어 있고 patterns만 정의되어 있어, 룩업 테이블만
    쓰던 이터레이션 1~2에서는 182행이 통째로 미추출이었다. 토큰 **전체 일치**일 때만 적용한다 —
    부분 일치를 허용하면 "연태고량주500ml"처럼 붙어 있는 상품명에서 용량만 뜯어내 base_name을
    훼손한다. 룩업(values/surface_forms)을 먼저 보고, 거기 없을 때만 패턴을 시도한다.
    """
    patterns = []
    for attr_type, spec in ontology.get("attribute_schema", {}).items():
        for pat in spec.get("patterns") or []:
            patterns.append((attr_type, re.compile(pat)))
    return patterns


def build_itemlike_check(ontology, known):
    """남은 이름이 '품목다운가'를 판정한다.

    remainder-known 가드를 풀자 "가라아게7p"->"7p", "계란추가"->"추가"처럼 품목이 아닌 조각만
    남는 사고가 났다. 관측 여부 대신 **품목의 형태**를 본다 — 알려진 품목명이거나, 머리명사로
    끝나거나, 품목명 완성 대상이면 품목답다고 본다.
    """
    heads = sorted((h[0] for h in ontology.get("category_mapping", {}).get("head_noun_rules", [])),
                   key=len, reverse=True)
    completion = set(ontology.get("head_completion", {}))
    cores = ontology.get("item_core_modifiers", {})
    # 품목사전은 관측 여부와 무관한 표준 품목명 목록이다. 관측 집합(known)만 쓰면 이 데이터셋에
    # 한 번도 단독으로 안 나온 품목("비빔밀면")을 영영 품목으로 인정하지 못한다.
    dictionary = set(ontology.get("item_dictionary", {}).get("items", []))

    def itemlike(rest):
        if len(rest) < 2 or not re.search(r"[가-힣]", rest):
            return False
        if rest in known or rest in completion or rest in cores or rest in dictionary:
            return True
        return any(rest.endswith(h) for h in heads)
    return itemlike


def build_item_core_guard(ontology):
    """더 이상 떼면 안 되는 지점을 판정하는 검사기.

    두 가지를 막는다.
      1. **품목핵 수식어** — "로제파스타"의 로제, "베이컨필라프"의 베이컨은 소스·구성이 아니라
         품목명 그 자체다. 여기서 멈추지 않으면 전부 "파스타"·"필라프"로 뭉개진다.
      2. **재료만 남는 경우** — "마라새우"에서 마라를 떼면 "새우"만 남는데 새우는 재료지 품목이
         아니다. 깐풍새우와 같은 단위로 관리하려면 떼지 않아야 한다.
    """
    core = ontology.get("item_core_modifiers", {})
    ingredients = set((ontology.get("attribute_schema", {})
                       .get("재료", {}).get("fused_only_forms") or {}))
    # 재료 어휘이면서 동시에 그 자체가 품목인 것이 있다(족발·만두·치킨). 머리명사로 등록돼
    # 있으면 "재료 단독" 취소 규칙에서 빼야 한다 — 안 그러면 "족발앞다리"에서 부위조차 못 뗀다.
    heads = {h[0] for h in ontology.get("category_mapping", {}).get("head_noun_rules", [])}
    ingredients -= heads
    # 정식·한상·덮밥 앞의 재료는 품목의 일부다 — "고등어정식"을 "정식"으로 벗기면 의미가 없다.
    ing_core_heads = tuple(ontology.get("ingredient_core_heads", []))
    all_ingredients = set((ontology.get("attribute_schema", {})
                           .get("재료", {}).get("fused_only_forms") or {}))

    def blocked(rest, surface=None):
        if rest in ingredients:
            return True                       # 재료 단독 -> 취소 ("마라새우"의 새우)
        # 떼려는 수식어가 결과 품목의 핵이면 정지한다. 결과에 도달하는 것 자체를 막으면
        # "도토리물막국수"에서 도토리조차 못 뗀다 — 막아야 할 것은 "로제파스타"의 로제다.
        if surface and rest in core and surface in core[rest]:
            return True
        # 재료를 뗐더니 정식류만 남는다면 그 재료가 품목의 핵이다.
        if surface and surface in all_ingredients and rest in ing_core_heads:
            return True
        return False
    return blocked


SENTENCE_IN_NAME_RE = re.compile(
    r"(요|죠|네요|습니다|입니다|다면|해서|하고|해요|세요|까지|처럼|보다|만든|넣어본|골라먹는|드세요|"
    r"부담스럽|매워요|추억|연구해)")


def rescue_from_sentence(records, itemlike, protected, min_len=10):
    """서술형 문장이 섞인 긴 이름에서 품목만 건져낸다.

    괄호 밖에 설명이 붙는 경우가 있다("유산슬밥- 부드러운 요리! 양이 많아...").
    어미 **뒤**와 하이픈 **앞**을 각각 후보로 보고, 품목다운 쪽을 채택한다.
    둘 다 아니면 손대지 않는다 — 억지로 자르면 멀쩡한 긴 상품명이 깨진다.
    """
    n = 0
    for r in records:
        base = r["normalized_base_name"]
        if not base or len(base) < min_len or base in protected:
            continue
        if not SENTENCE_IN_NAME_RE.search(base):
            continue
        cands = []
        for m in SENTENCE_IN_NAME_RE.finditer(base):
            tail = base[m.end():].strip("+-&")
            if tail:
                cands.append(tail)
        if "-" in base:
            cands.append(base.split("-")[0].strip("+-&"))
        # 가장 **짧으면서** 품목다운 조각을 고른다. 긴 쪽을 고르면 "넣어본딸기케이크"처럼
        # 문장 꼬리가 그대로 남는다. itemlike가 사전·머리명사를 요구하므로 과도한 절단은 막힌다.
        picked = next((c for c in sorted(set(cands), key=len) if itemlike(c)), None)
        if picked and picked != base:
            r["normalized_base_name"] = picked
            r["normalized_display_name"] = picked
            n += 1
    return n


def complete_head_names(records, completion):
    """소스명만 남은 이름에 품목명을 붙인다("바지락버진오일" -> "오일" -> "오일파스타")."""
    n = 0
    for r in records:
        target = completion.get(r["normalized_base_name"])
        if target:
            r["normalized_base_name"] = target
            r["normalized_display_name"] = target
            n += 1
    return n


def build_prefix_only_axes(ontology):
    """접두에서만 떼야 하는 축. 한국어 상품명은 머리명사가 뒤에 오므로, 재료·스타일을 접미로
    떼면 "스노윙치킨"의 치킨이 잘려 "스노윙"이 남는다 — 품목을 버리고 수식어를 남기는 셈이다."""
    return {name for name, spec in ontology.get("attribute_schema", {}).items()
            if spec.get("position") == "prefix"}


def build_fused_surface_lookup(ontology, min_len=2, skip_types=("제공구성",)):
    """토큰에 융합된 속성을 떼기 위한 {표면형: (attr_type, 정준값)} 목록.

    "아이스아메리카노"는 공백이 없어 한 토큰이라 토큰 완전일치로는 온도가 분리되지 않는다.
    그렇다고 부분일치를 무조건 허용하면 "대패삼겹살"의 "대"가 사이즈로 뜯긴다. 그래서
    split_fused_attributes()가 **나머지 부분이 이미 존재하는 base_name일 때만** 분리한다.

    - min_len=2: "大라멘"처럼 한 글자 표면형은 제외한다. "소갈비살"->"갈비살"처럼 실제 상품이
      남는 오분해를 막기 위한 안전장치이며, 한 글자를 살리려는 이득보다 위험이 크다.
    - skip_types: 제공구성(세트)은 이름에 남기기로 한 축이므로 분리 대상이 아니다.
    """
    lookup = {}
    for attr_type, spec in ontology.get("attribute_schema", {}).items():
        # scoped_only 축은 base_scoped_forms로만 동작한다 — values를 전역 룩업에 넣으면
        # 맛 축이 새어 "바닐라라떼"가 "라떼"로 병합된다.
        if attr_type in skip_types or spec.get("scoped_only"):
            continue
        for value in spec.get("values", []):
            if len(value) >= min_len:
                lookup.setdefault(value, (attr_type, value))
        for surface, target in (spec.get("surface_forms") or {}).items():
            if len(surface.strip()) >= min_len and " " not in surface.strip():
                lookup.setdefault(surface.strip(), (attr_type, target))
        # fused_only_forms는 융합 분리 전용 — 토큰 완전일치 대상에는 넣지 않는다.
        # "핸드드립"·"콜드브루"처럼 그 자체가 상품명인 표기를 토큰 단계에서 빼면 base_name이 비어버린다.
        # fused_only_forms는 사람이 건별로 등록한 화이트리스트라 min_len을 적용하지 않는다.
        # '병'(병맥주/병코카콜라)처럼 한 글자여도 remainder-known 가드가 오분해를 막는다
        # ('메밀전병'->'메밀전'은 관측된 base_name이 아니므로 걸러진다).
        for surface, target in (spec.get("fused_only_forms") or {}).items():
            if surface.strip():
                lookup.setdefault(surface.strip(), (attr_type, target))
    return lookup


def strip_store_brand(records, known, protected, attr_type="브랜드", aliases=None, core_guard=None):
    """매장 상호가 품목명 앞에 붙은 것을 뗀다("미르중식"의 "미르 탕수육" -> "탕수육").

    어휘를 미리 등록하지 않고 같은 행의 매장명 컬럼과 대조해 판정한다. 매장명의 앞부분을 길이를
    줄여가며 접두로 시도하고, 뗀 나머지가 이미 관측된 품목일 때만 적용한다.
    **접두일 때만** 한다 — 접미까지 허용하면 매장 '날라멘'의 '닭다리날라멘'이 '닭다리'로 잘린다.
    """
    n = 0
    for r in records:
        base = r["normalized_base_name"]
        store = (r.get("매장명") or "").strip()
        if not base or not store or base in protected:
            continue
        head = store.split(" ")[0]
        candidates = [head] + list((aliases or {}).get(head, []))
        # 브랜드 접두는 2글자 이상이어야 한다 — 1글자를 허용하면 매장 '칼국수마을'의
        # '칼국수'가 '칼'로 걸려 품목이 '국수'로 파괴된다.
        candidates = sorted({c for c in candidates if c and len(c) >= 2}, key=len, reverse=True)
        for cand in candidates:
            if base.startswith(cand) and len(base) > len(cand):
                rest = base[len(cand):].strip("+-&")
                if len(rest) >= 2 and rest in known:
                    attributes = json.loads(r["attributes_json"] or "{}")
                    attributes[attr_type] = cand
                    r["attributes_json"] = json.dumps(attributes, ensure_ascii=False)
                    r["normalized_base_name"] = rest
                    r["normalized_display_name"] = rest
                    n += 1
                    break
        else:
            pass
        if r["normalized_base_name"] != base:
            continue
        # 짧은 접두부터 시도한다 = 남는 품목이 가장 길어진다. 긴 접두부터 하면 매장 "산향한정식"의
        # "산향한"이 먼저 걸려 "한정식"이 "정식"으로 잘린다.
        for size in range(2, len(head) + 1):
            prefix = head[:size]
            if not base.startswith(prefix):
                continue
            rest = base[len(prefix):].strip("+-&")
            if len(rest) < 2 or rest not in known:
                continue
            if core_guard and core_guard(rest):
                continue
            attributes = json.loads(r["attributes_json"] or "{}")
            attributes[attr_type] = prefix
            r["attributes_json"] = json.dumps(attributes, ensure_ascii=False)
            r["normalized_base_name"] = rest
            r["normalized_display_name"] = rest
            n += 1
            break
    return n


def strip_unconditional(records, forms, protected, prefix_only=frozenset(), core_guard=None, itemlike=None, min_rest=2):
    """상품명일 리 없는 수식어는 remainder-known 가드 없이 제거한다.

    가드는 "재료·사이즈처럼 품목 정체성이 될 수 있는 축"을 위한 안전장치다. '국내산'·'매콤한'·
    '오늘삶은'처럼 어휘 자체가 상품명이 될 수 없는 축까지 가드를 걸면, 나머지가 처음 보는
    이름일 때("국내산생족발" -> "생족발"은 미관측) 수식어가 영영 안 떨어진다.
    """
    n = 0
    for r in records:
        for _ in range(MAX_FUSED_PASSES):
            base = r["normalized_base_name"]
            if not base or base in protected:
                break
            applied = False
            for surface, (attr_type, value) in forms.items():
                is_prefix = base.startswith(surface)
                if is_prefix:
                    rest = base[len(surface):]
                elif attr_type not in prefix_only and base.endswith(surface):
                    rest = base[: -len(surface)]
                else:
                    continue
                rest = rest.strip("+-&")
                if len(rest) < min_rest or rest in protected:
                    continue
                # core_guard(재료 단독 방지)는 접두 제거에만 건다 — "계란추가"처럼 접미를 뗐을 때
                # 남는 재료는 그 자체가 품목이다.
                if is_prefix and core_guard and core_guard(rest, surface):
                    continue
                # 남는 이름이 품목다워야 한다 — 노이즈(attr_type None)는 예외 없이 뗀다.
                # 품목다움 검사는 속성 축 전체에 건다(노이즈는 예외). 스타일까지 무제한으로 풀면
                # 한 글자 표면형이 품목을 파괴한다 — "생선까스"의 '생'이 잘려 "선카츠"가 됐다.
                if attr_type and itemlike and not itemlike(rest):
                    continue
                if attr_type:
                    attributes = json.loads(r["attributes_json"] or "{}")
                    prev = attributes.get(attr_type)
                    attributes[attr_type] = f"{value}+{prev}" if prev else value
                    r["attributes_json"] = json.dumps(attributes, ensure_ascii=False)
                r["normalized_base_name"] = rest
                r["normalized_display_name"] = rest
                n += 1
                applied = True
                break
            if not applied:
                break
    return n


TRAILING_QTY_RE = re.compile(r"(?<=[가-힣A-Za-z])(\d+(?:p|ea|개|미|장|조각|마리|인분))$")
# 단위 없는 후행 숫자("고기만두4"). 남는 이름이 품목다울 때만 뗀다 — "짜장2","오늘의커피5"처럼
# 숫자가 메뉴 번호인 경우와 구분이 안 되므로 품목다움 검사를 반드시 통과시킨다.
TRAILING_BARE_NUM_RE = re.compile(r"(?<=[가-힣])(\d{1,2})$")


def strip_trailing_quantity(records, protected, min_rest=2, itemlike=None):
    """이름 끝에 붙은 수량을 뗀다("가라아게7p" -> "가라아게" + 수량 7p).

    토큰 완전일치 패턴은 "7p"가 따로 떨어져 있을 때만 잡는다. 공백 없이 붙은 경우를 위해
    접미 전용으로 한 번 더 본다 — 앞이 한글·영문이어야 하므로 "12p"(단독)는 대상이 아니다.
    """
    n = 0
    for r in records:
        base = r["normalized_base_name"]
        if not base or base in protected:
            continue
        m = TRAILING_QTY_RE.search(base)
        bare = False
        if not m:
            m = TRAILING_BARE_NUM_RE.search(base)
            bare = bool(m)
        if not m:
            continue
        rest = base[: m.start()].strip("+-&")
        if len(rest) < min_rest:
            continue
        if bare and (not itemlike or not itemlike(rest)):
            continue
        attributes = json.loads(r["attributes_json"] or "{}")
        attributes.setdefault("수량", m.group(1))
        r["attributes_json"] = json.dumps(attributes, ensure_ascii=False)
        r["normalized_base_name"] = rest
        r["normalized_display_name"] = rest
        n += 1
    return n


def strip_infix_noise(records, noise_forms, protected, min_rest=2):
    """이름 중간에 낀 노이즈를 제거한다("먹물퐁당리조또"의 퐁당).

    접두·접미만 보면 가운데 낀 수식어가 영영 남는다. 노이즈는 큐레이션된 목록이라 위치를
    가리지 않아도 안전하다 — 다만 제거 후 남는 이름이 너무 짧아지면 건드리지 않는다.
    """
    n = 0
    ordered = sorted(noise_forms, key=len, reverse=True)
    for r in records:
        base = r["normalized_base_name"]
        if not base or base in protected:
            continue
        for surface in ordered:
            if len(surface) < 2 or surface not in base:
                continue
            if base.startswith(surface) or base.endswith(surface):
                continue                       # 접두·접미는 다른 단계가 처리한다
            rest = base.replace(surface, "", 1).strip("+-&")
            if len(rest) < min_rest or rest in protected:
                continue
            r["normalized_base_name"] = rest
            r["normalized_display_name"] = rest
            base = rest
            n += 1
    return n


def build_unconditional_forms(ontology):
    """가드 없이 뗄 수식어 {표면형: (attr_type, 값)}. 축의 unconditional 플래그와 노이즈 목록."""
    forms = {}
    for attr_type, spec in ontology.get("attribute_schema", {}).items():
        if not spec.get("unconditional"):
            continue
        for surface, target in (spec.get("fused_only_forms") or {}).items():
            forms.setdefault(surface, (attr_type, target))
        for surface, target in (spec.get("surface_forms") or {}).items():
            forms.setdefault(surface, (attr_type, target))
    for surface in ontology.get("noise_modifiers", {}):
        if len(surface) >= 2:
            forms.setdefault(surface, (None, None))
    return dict(sorted(forms.items(), key=lambda kv: -len(kv[0])))


def split_fused_attributes(records, fused_lookup, protected, prefix_only=frozenset(), core_guard=None, scoped=None):
    """1패스에서 모인 base_name 집합을 근거로, 융합된 속성을 2패스에서 떼어낸다.

    분리 조건은 하나다 — 표면형을 뗀 **나머지가 이미 관측된 base_name**일 것.
    이 데이터 근거가 없으면 건드리지 않는다("대패삼겹살"의 "패삼겹살"은 존재하지 않으므로 안전).
    """
    known = {r["normalized_base_name"] for r in records if r["normalized_base_name"]}
    n_split = 0
    for r in records:
        # 수식어가 겹쳐 붙은 이름("100원아메리카노추천")은 한 번에 다 떨어지지 않으므로 반복한다.
        for _ in range(MAX_FUSED_PASSES):
            base = r["normalized_base_name"]
            if not base or base in protected:
                break
            applied = False
            for surface, allowed in (scoped or {}).items():
                rest = None
                if base.startswith(surface):
                    rest = base[len(surface):]
                elif base.endswith(surface):
                    rest = base[: -len(surface)]
                rest = rest.strip("+-&") if rest else rest
                if not rest or rest not in allowed or rest not in known:
                    continue
                attr_type, value = allowed[rest]
                attributes = json.loads(r["attributes_json"] or "{}")
                if attr_type in attributes:
                    continue
                attributes[attr_type] = value
                r["attributes_json"] = json.dumps(attributes, ensure_ascii=False)
                r["normalized_base_name"] = rest
                r["normalized_display_name"] = rest
                n_split += 1
                applied = True
                break
            if applied:
                continue
            for surface, (attr_type, value) in fused_lookup.items():
                rest = None
                if base.startswith(surface):
                    rest = base[len(surface):]
                elif attr_type not in prefix_only and base.endswith(surface):
                    rest = base[: -len(surface)]
                # 수식어를 떼면 분리자만 남을 수 있다("아메리카노-4개국원두블렌딩" -> "아메리카노-")
                rest = rest.strip("+-&") if rest else rest
                # protected는 "이 이름을 쪼개지 마라"는 뜻이므로 base에만 적용한다. 결과(rest)로
                # 나오는 것까지 막으면 "카페라떼ICE"가 "카페라떼"로 합쳐지지 못한다.
                if not rest or rest not in known:
                    continue
                if core_guard and core_guard(rest, surface):
                    continue
                attributes = json.loads(r["attributes_json"] or "{}")
                if attr_type:  # noise_modifiers는 값을 남기지 않고 버린다
                    # 한 축에 값이 여러 개일 수 있다("묵은지참치김밥" = 재료 2종). 축당 1개로
                    # 막으면 첫 수식어만 떨어지고 "참치김밥"에서 멈춘다.
                    prev = attributes.get(attr_type)
                    attributes[attr_type] = f"{value}+{prev}" if prev else value
                    r["attributes_json"] = json.dumps(attributes, ensure_ascii=False)
                r["normalized_base_name"] = rest
                r["normalized_display_name"] = rest
                n_split += 1
                applied = True
                break
            if not applied:
                break
    return n_split


def promote_component_sets(records, known, dictionary=frozenset()):
    """구성 요소가 **실재 품목** 2개 이상이면 세트로 승격한다.

    괄호 안의 '+'를 일괄로 세트로 보면 "베페쏘(베이컨+페퍼로니+소세지)"의 피자 토핑이 세트가 된다.
    그래서 요소가 실제로 관측된 품목명일 때만 인정한다 — "비돈(비빔밀면+돈까스)"는 두 요소가
    모두 품목이라 세트이고, 토핑 나열은 품목이 아니라 세트가 아니다.
    """
    def longest_known_suffix(text):
        # 구성 요소 끝의 수량 표기는 품목 판정에 방해가 된다("고기만두4" -> "고기만두").
        text = re.sub(r"\d+$", "", text)
        for i in range(len(text)):
            piece = text[i:]
            if (piece in known or piece in dictionary) and len(piece) >= 2:
                return piece
        return None

    n = 0
    for r in records:
        attributes = json.loads(r["attributes_json"] or "{}")
        if "구성품" in attributes:
            continue
        base = r["normalized_base_name"]
        paren = [p for p in (r.get("_paren_tokens") or []) if p not in ("+", "&")]
        if len(paren) >= 2:
            parts = paren                     # 괄호가 구성을 담고 있으면 그것이 가장 정확하다
        elif "+" in base:
            parts = [p for p in base.split("+") if p]
        else:
            parts = []
        if len(parts) < 2:
            continue
        resolved = [longest_known_suffix(p) for p in parts]
        resolved = [x for x in resolved if x]
        if len(resolved) < 2:
            continue
        if len(set(resolved)) == 1:
            # 괄호 안이 같은 품목의 변형 나열이면("찐만두(고기만두4.김치만두4)") 세트가 아니라
            # 그 품목이다. 앞에 붙은 재료·수량은 이미 속성으로 빠져 있다.
            single = resolved[0]
            if r["normalized_base_name"] != single:
                r["normalized_base_name"] = single
                r["normalized_display_name"] = single
                n += 1
            continue
        head = resolved[0]
        attributes["구성품"] = "+".join(resolved)
        attributes["제공구성"] = "세트"
        r["attributes_json"] = json.dumps(attributes, ensure_ascii=False)
        r["normalized_base_name"] = head if head.endswith("세트") else head + "세트"
        r["normalized_display_name"] = r["normalized_base_name"]
        n += 1
    return n


def build_attribute_prefix_lookup(ontology):
    """접두 융합형 분리용 {접두사: (attr_type, 정준값)} 화이트리스트.

    "가브리보쌈"처럼 부위가 상품명에 붙어 한 토큰이 된 경우만 처리한다. 토큰 부분일치를 일반적으로
    허용하면 "대패삼겹살"의 "대"가 사이즈로 뜯기므로, ontology가 명시한 prefix_forms에만 적용한다.
    """
    lookup = {}
    for attr_type, spec in ontology.get("attribute_schema", {}).items():
        for prefix, target in (spec.get("prefix_forms") or {}).items():
            lookup[prefix] = (attr_type, target)
    return lookup


def canonical_pattern_value(token):
    """패턴으로 뽑은 값의 표기를 통일한다: 공백 제거 + 라틴 단위 소문자화(500ML -> 500ml)."""
    return WS_RE.sub("", token).lower() if re.search(r"[A-Za-z]", token) else WS_RE.sub("", token)


def _refine(tokens):
    # 잔여 괄호는 삭제가 아니라 토큰 경계로 쓴다 — "앞발(대"를 통째로 두면 "대"가 사이즈 속성으로
    # 분리되지 못해 (대)/(소)만 다른 동일 상품이 서로 다른 엔티티로 남는다.
    tokens = [t for tok in tokens for t in STRAY_BRACKET_RE.split(tok)]
    tokens = [t for tok in tokens for t in SEPARATOR_SPLIT_RE.split(tok)]
    return [t for t in tokens if t]


def tokenize(raw_name):
    """토큰을 (최상위, 괄호 안) 두 갈래로 나눠 돌려준다.

    세트 판정이 이 구분에 걸려 있다. 괄호 **밖**의 `+`는 독립 메뉴를 잇는 세트 구성이지만
    ("족발+쟁반국수"), 괄호 **안**의 `+`는 재료·토핑 나열이다("베페쏘(베이컨+페퍼로니+소세지)",
    "비돈(비빔밀면+돈가스)", "수제왕김말이(오징어+김치)"). 둘을 섞으면 피자 토핑이 세트로 둔갑한다.
    """
    paren_raw = [p for p in PAREN_RE.findall(raw_name)
                 if not LATIN_GLOSS_RE.fullmatch(p.strip())
                 and not (len(p.strip()) >= 5 and SENTENCE_PAREN_RE.search(p))]
    base = PAREN_RE.sub(" ", raw_name)
    base = PUNCT_RE.sub(" ", base)
    base = WS_RE.sub(" ", base).strip()
    top = base.split(" ") if base else []
    paren = []
    for p in paren_raw:
        # 괄호 안에도 구두점 정규화를 적용한다 — 빠뜨리면 "만두(김치, 고기)"의 콤마가 살아남아
        # base_name이 "만두김치,고기"가 된다.
        cleaned = WS_RE.sub(" ", PUNCT_RE.sub(" ", p)).strip()
        paren.extend(cleaned.split(" "))
    return _refine(top), _refine(paren)


def normalize_row(raw_name, abbr_lookup, foreign_lookup, attr_lookup, attr_patterns,
                  attr_prefixes, oov_counter, substring_canonicalizer=None, noise_tokens=frozenset(),
                  cooking_strip_re=None, item_names=frozenset(), head_suffixes=()):
    raw_trim = PIECE_UNIT_RE.sub(lambda m: m.group(1) + "p", raw_name.strip())
    abbr_expanded = False

    # 1) 축약어 전체일치 우선 확장 (예: "아아" -> "아이스아메리카노")
    alias_attributes = {}
    if raw_trim in abbr_lookup:
        raw_trim, alias_attributes = abbr_lookup[raw_trim]
        abbr_expanded = True

    # 1-0-0-00) 가격 표기 제거, '/' 선택지 분리
    raw_trim = PRICE_RE.sub(" ", raw_trim)
    raw_trim = YEAR_RE.sub(" ", raw_trim)   # "2026 설선물"의 연도는 상품명이 아니다
    choice_rest = None
    m_choice = SLASH_CHOICE_RE.match(raw_trim.strip())
    if m_choice:
        parts = [x.strip() for x in raw_trim.strip().split("/") if x.strip()]
        # 첫 조각이 이미 품목일 때만 대표로 삼는다. "바닐라/헤이즐넛 라떼"처럼 머리명사가
        # 마지막 조각에만 있으면 첫 조각("바닐라")은 품목이 아니라 수식어다.
        first = WS_RE.sub("", parts[0]) if parts else ""
        if len(parts) >= 2 and (first in item_names or
                                any(first.endswith(h) for h in head_suffixes)):
            raw_trim, choice_rest = parts[0], "/".join(parts[1:])

    # 1-0-0-0) 정식류 앞 조리법 표기 통일 ("고등어구이정식" -> "고등어정식")
    if cooking_strip_re:
        stripped_cooking = cooking_strip_re.search(raw_trim)
        if stripped_cooking:
            raw_trim = cooking_strip_re.sub(lambda m: m.group(2), raw_trim)

    # 1-0-0) 메뉴판 순번 접두, 한자·이모지, 1/2 사이즈 선처리
    raw_trim = LEADING_INDEX_RE.sub("", raw_trim)
    raw_trim = EXOTIC_CHAR_RE.sub(" ", raw_trim)
    half_size = bool(HALF_SIZE_RE.search(raw_trim))
    if half_size:
        raw_trim = HALF_SIZE_RE.sub(" ", raw_trim)

    # 1-0) 대괄호 홍보 문구 분리
    promo_phrases = [t.strip() for t in SQUARE_BRACKET_RE.findall(raw_trim) if t.strip()]
    if promo_phrases:
        raw_trim = SQUARE_BRACKET_RE.sub(" ", raw_trim)

    # 1-1) substring 사전 항목 치환 (치즈돈가스 -> 치즈돈까스, 생선가스 -> 생선카츠)
    if substring_canonicalizer:
        raw_trim = substring_canonicalizer(raw_trim)

    # 1-2) 세트 표기 통일 (셋트/set/SET -> 세트). 토큰화 전에 해야 "카레set" 같은 접미 융합형도 잡힌다.
    for rex, rep in SET_VARIANT_RES:
        raw_trim = rex.sub(rep, raw_trim)

    top_tokens, paren_tokens = tokenize(raw_trim)

    attributes = dict(alias_attributes)
    if choice_rest:
        attributes["선택지"] = choice_rest
    if half_size:
        attributes["사이즈"] = "1/2"
    for phrase in promo_phrases:
        key = WS_RE.sub("", phrase).lower()
        hit = attr_lookup.get(key)
        if hit and hit[0] == "프로모션":
            attributes["프로모션"] = hit[1]
        else:
            attributes["홍보문구"] = phrase if "홍보문구" not in attributes else attributes["홍보문구"] + ";" + phrase
    oov_tokens = []

    def consume(tokens):
        """토큰에서 속성을 빼내고 base_name에 남길 토큰만 돌려준다."""
        kept = []
        for tok in tokens:
            # 2) 세트 변형 라벨 분리 ("A." 단독 / "런치세트A"의 접미 A)
            m = SET_LABEL_STANDALONE_RE.match(tok)
            if m:
                attributes["세트라벨"] = m.group(1)
                continue
            m = SET_LABEL_NUMERIC_RE.match(tok)
            if m:
                attributes["세트라벨"] = m.group(1)
                continue
            m = SET_LABEL_SUFFIX_RE.match(tok)
            if m:
                attributes["세트라벨"] = m.group(2)
                tok = m.group(1)

            key = tok.strip().lower()
            # 3) 외래어 사전으로 정준형 치환
            canonical = foreign_lookup.get(key, tok)
            canon_key = canonical.strip().lower()

            # 4) 속성 스키마에 등록된 값이면 base_name에서 분리해 속성으로 이동
            if canon_key in attr_lookup:
                attr_type, attr_value = attr_lookup[canon_key]
                attributes[attr_type] = attr_value
                continue

            # 4-1) 룩업에 없으면 정규식 속성(용량/수량 등)을 토큰 전체 일치로 시도
            matched_pattern = False
            for attr_type, compiled in attr_patterns:
                if compiled.fullmatch(canonical.strip()):
                    attributes[attr_type] = canonical_pattern_value(canonical)
                    matched_pattern = True
                    break
            if matched_pattern:
                continue

            # 4-1-5) 노이즈 수식어는 토큰 단계에서 바로 버린다. 융합 분리는 remainder-known
            #        가드 때문에 "하우스 레몬티"처럼 나머지가 미관측이면 못 떼는데,
            #        토큰으로 떨어져 있으면 그 제약이 필요 없다.
            if canon_key in noise_tokens:
                continue

            # 4-2) 접두 융합형 분리 ("가브리보쌈" -> 부위=가브리살 + "보쌈"). 화이트리스트만.
            for prefix, (attr_type, attr_value) in attr_prefixes.items():
                if canonical.startswith(prefix) and len(canonical) > len(prefix):
                    attributes[attr_type] = attr_value
                    canonical = canonical[len(prefix):]
                    break

            kept.append(canonical)

            # 5) 사전에도 속성표에도 없는 순수 영문 짧은 토큰은 OOV 후보로 수집
            if key not in foreign_lookup and re.fullmatch(r"[A-Za-z]{2,8}", tok):
                oov_tokens.append(tok)
                oov_counter[tok] += 1
        return kept

    top_kept = consume(top_tokens)
    paren_kept = consume(paren_tokens)

    # 6) 세트 판정 — 괄호 밖 '+'로 갈린 구성이 2개 이상일 때만. 구성 정보는 base_name에서 축약되므로
    #    `구성품` 속성에 원래 순서대로 보존한다.
    groups, current = [], []
    for tok in top_kept:
        if tok in COMPONENT_SEPARATORS:
            groups.append(current)
            current = []
        else:
            current.append(tok)
    groups.append(current)
    # 첫 구성품이 통째로 속성이 되어 비면 머리 명사가 괄호 안에만 남는다
    # ("가브리(마늘보쌈) 대+막국수" -> 가브리=부위, 대=사이즈 소진). 그 자리를 괄호 토큰으로 메운다.
    if groups and not groups[0] and paren_kept:
        groups[0] = list(paren_kept)
    components = ["".join(g) for g in groups]
    components = [c for c in components if c and not TRIVIAL_COMPONENT_RE.match(c)]
    is_set = len(components) >= 2

    # 한국어 메뉴명의 띄어쓰기는 매장마다 임의적이라("돈코츠라멘" vs "돈코츠 라멘") 공백을 남기면
    # 동일 상품이 서로 다른 식별자를 갖는다. base_name은 공백을 모두 제거한 정준 식별키로 두고,
    # 사람이 읽는 표기는 display_name에 별도 보존한다.
    if is_set:
        # 구성 품목이 이름에 적혀 있으므로 base_name은 첫 구성품 그대로 둔다 — "탕수육세트" 같은
        # 인위적 이름을 만들지 않고 실제 상품명(탕수육)을 식별자로 쓴다. 세트라는 사실은
        # 제공구성=세트가, 구성 내역은 구성품이 보존한다.
        # 사용자 정책(iter25): 품목 간 '+' 조합은 세트로 구분한다. 첫 구성품 뒤에 "세트"를 붙여
        # "비돈(비빔밀면+돈까스)" -> "비빔밀면세트"가 되게 한다. 구성 내역은 구성품에 보존한다.
        attributes["구성품"] = "+".join(components)
        attributes["제공구성"] = "세트"
        head = components[0]
        base_name = head if head.endswith("세트") else head + "세트"
        display_name = base_name
    else:
        # 속성이 빠져나가면 분리자만 끝에 남을 수 있다("등뼈김치찜-중" -> "등뼈김치찜-").
        # 최상위 이름 자체가 세트면("반찬세트 (무말랭이+...)") 괄호 구성보다 그것이 품목명이다.
        top_joined = "".join(top_kept).strip("+-&")
        top_is_set = "세트" in top_joined and bool(paren_kept)
        if top_is_set:
            attributes.setdefault("구성품", "+".join(x for x in paren_kept if x != "+"))
            attributes["제공구성"] = "세트"
        # 괄호 안 내용(주로 재료·부연)은 **앞**에 붙인다. 뒤에 두면 "만두김치고기"가 되어
        # 재료 분리가 막힌다("만두김치"는 실재 품목이 아니라 remainder 가드에 걸림).
        # 앞에 두면 "김치고기만두" -> "고기만두" -> "만두"로 단계적으로 떨어진다.
        if top_is_set:
            display_name = " ".join(top_kept).strip().strip("+-&").strip()
            base_name = top_joined
        else:
            display_name = " ".join(paren_kept + top_kept).strip().strip("+-&").strip()
            base_name = "".join(paren_kept + top_kept).strip().strip("+-&")

    # 7) 품목이 적혀 있지 않은 세트("런치세트", "2인 세트메뉴")는 이름에 세트를 남긴 채 제공구성만 표시한다.
    #    표기를 base_name에서 빼면 "베이직 세트"->"베이직"처럼 상품명이 공허해진다(ontology v0.4.0 caution).
    if "세트" in base_name:
        attributes["제공구성"] = "세트"

    # 모든 토큰이 속성으로 분류되면 base_name이 비어 하류 블로킹/클러스터링에서 행이 소실된다.
    # 원문을 되살려 유실을 막고, 호출부가 집계할 수 있게 fallback 여부를 함께 돌려준다.
    base_name_fallback = not base_name and bool(raw_name.strip())
    if base_name_fallback:
        ft, fp = tokenize(raw_name.strip())
        display_name = " ".join(ft + fp).strip("+- ") or raw_name.strip()
        base_name = "".join(ft + fp).strip("+-") or raw_name.strip()
    return (base_name, display_name, attributes, abbr_expanded, oov_tokens,
            base_name_fallback, list(paren_kept))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", required=True, help="원본 CSV (컬럼: 매장명,업종업태,지역,원시상품명,업종)")
    ap.add_argument("--foreign-dict", required=True)
    ap.add_argument("--abbr-dict", required=True)
    ap.add_argument("--ontology", required=True, help="product_ontology.json (attribute_schema 사용)")
    ap.add_argument("--output", required=True)
    ap.add_argument("--oov-output", required=True)
    args = ap.parse_args()

    foreign_dict = load_dict(args.foreign_dict)
    foreign_lookup = build_foreign_lookup(foreign_dict)
    substring_canonicalizer = build_substring_canonicalizer(foreign_dict)
    abbr_lookup = build_abbr_lookup(load_dict(args.abbr_dict))
    ontology = load_dict(args.ontology)
    attr_lookup = build_attribute_value_lookup(ontology)
    attr_patterns = build_attribute_pattern_list(ontology)
    attr_prefixes = build_attribute_prefix_lookup(ontology)
    # 토큰 단계 노이즈 제거는 protected_base_names의 접두를 건드리면 안 된다.
    # "카페"를 토큰으로 지우면 "카페 라떼"만 "라떼"가 되고 "카페라떼"(보호됨)와 갈린다.
    _protected = set(ontology.get("protected_base_names", []))
    item_names = set(ontology.get("item_dictionary", {}).get("items", []))
    head_suffixes = tuple(sorted((h[0] for h in ontology.get("category_mapping", {})
                                  .get("head_noun_rules", [])), key=len, reverse=True))
    _cs = ontology.get("head_cooking_strip") or {}
    cooking_strip_re = (re.compile("(" + "|".join(_cs["cooking"]) + ")(" + "|".join(_cs["heads"]) + ")")
                        if _cs.get("cooking") and _cs.get("heads") else None)
    noise_tokens = {k.strip().lower() for k in ontology.get("noise_modifiers", {})
                    if not any(pn.startswith(k) and pn != k for pn in _protected)}

    oov_counter = Counter()
    oov_examples = {}
    n_rows = 0
    n_abbr = 0
    n_empty_raw_name = 0
    n_base_fallback = 0

    # 융합 속성 분리(2패스)는 전체 base_name 집합을 근거로 판단하므로 스트리밍이 아니라 버퍼링한다.
    with open(args.input, "r", encoding="utf-8-sig", newline="") as fin:
        reader = csv.DictReader(fin)
        # 하류 스크립트(blocking.py/clustering.py)는 항상 "원시상품명" 필드를 기대하므로,
        # 입력 컬럼이 "메뉴명"이었다면 별칭 컬럼으로 "원시상품명"을 추가해 스키마를 통일한다.
        has_raw_name_col = "원시상품명" in (reader.fieldnames or [])
        fieldnames = list(reader.fieldnames)
        if not has_raw_name_col:
            fieldnames = fieldnames + ["원시상품명"]
        fieldnames = fieldnames + [
            "normalized_base_name", "normalized_display_name", "attributes_json",
            "abbr_expanded", "oov_tokens"
        ]
        records = []
        for row in reader:
            n_rows += 1
            raw_name, matched_key = get_raw_name(row)
            if not raw_name:
                n_empty_raw_name += 1
            if not has_raw_name_col:
                row["원시상품명"] = raw_name
            (base_name, display_name, attributes, abbr_expanded, oov_tokens, fallback,
             paren_tokens_kept) = normalize_row(
                raw_name, abbr_lookup, foreign_lookup, attr_lookup, attr_patterns,
                attr_prefixes, oov_counter, substring_canonicalizer, noise_tokens,
                cooking_strip_re, item_names, head_suffixes
            )
            if abbr_expanded:
                n_abbr += 1
            if fallback:
                n_base_fallback += 1
                print(f"WARN base_name_fallback row={n_rows} raw={raw_name!r} "
                      f"attributes={json.dumps(attributes, ensure_ascii=False)}", file=sys.stderr)
            for tok in oov_tokens:
                oov_examples.setdefault(tok, raw_name)

            row["normalized_base_name"] = base_name
            row["normalized_display_name"] = display_name
            row["attributes_json"] = json.dumps(attributes, ensure_ascii=False)
            row["abbr_expanded"] = str(abbr_expanded)
            row["oov_tokens"] = ";".join(oov_tokens)
            row["_paren_tokens"] = paren_tokens_kept
            records.append(row)

    fused_lookup = build_fused_surface_lookup(ontology)
    for surface in ontology.get("noise_modifiers", {}):
        fused_lookup.setdefault(surface, (None, None))
    protected = set(ontology.get("protected_base_names", []))
    prefix_only = build_prefix_only_axes(ontology)
    core_guard = build_item_core_guard(ontology)
    n_fused = split_fused_attributes(
        records, fused_lookup, protected, prefix_only, core_guard, build_base_scoped_lookup(ontology),
    )
    known_names = {r["normalized_base_name"] for r in records if r["normalized_base_name"]}
    n_brand = strip_store_brand(records, known_names, protected,
                                aliases=ontology.get("brand_aliases", {}),
                                core_guard=core_guard)
    itemlike = build_itemlike_check(ontology, known_names)
    # 중간 노이즈를 가장 먼저 뺀다 — "먹물퐁당리조또"에서 퐁당을 먼저 빼야 "먹물리조또"가 되고
    # 그 지점에서 품목핵(먹물)이 지켜진다. 순서를 바꾸면 "리조또"까지 벗겨진다.
    n_infix0 = strip_infix_noise(records, list(ontology.get("noise_modifiers", {})), protected)
    n_uncond = strip_unconditional(records, build_unconditional_forms(ontology), protected,
                                   prefix_only, core_guard, itemlike)
    known_names = {r["normalized_base_name"] for r in records if r["normalized_base_name"]}
    n_fused += split_fused_attributes(
        records, fused_lookup, protected, prefix_only, core_guard, build_base_scoped_lookup(ontology),
    )
    n_qty = strip_trailing_quantity(records, protected, itemlike=itemlike)
    n_infix = n_infix0 + strip_infix_noise(records, list(ontology.get("noise_modifiers", {})), protected)
    known_names = {r["normalized_base_name"] for r in records if r["normalized_base_name"]}
    itemlike = build_itemlike_check(ontology, known_names)
    n_uncond += strip_unconditional(records, build_unconditional_forms(ontology), protected,
                                    prefix_only, core_guard, itemlike)
    # 재료를 뗀 뒤에야 매장 브랜드가 접두로 드러나는 경우가 있다("닭다리날라멘" -> "날라멘").
    known_names = {r["normalized_base_name"] for r in records if r["normalized_base_name"]}
    n_brand += strip_store_brand(records, known_names, protected,
                                 aliases=ontology.get("brand_aliases", {}), core_guard=core_guard)
    n_rescue = rescue_from_sentence(records, itemlike, protected)
    n_head = complete_head_names(records, ontology.get("head_completion", {}))
    n_set = promote_component_sets(records, known_names,
                                   set(ontology.get("item_dictionary", {}).get("items", [])))
    # 브랜드를 뗀 뒤 새로 드러난 융합 수식어가 있을 수 있어 한 번 더 돌린다.
    n_fused += split_fused_attributes(
        records, fused_lookup, protected, prefix_only, core_guard, build_base_scoped_lookup(ontology),
    )

    with open(args.output, "w", encoding="utf-8-sig", newline="") as fout:
        writer = csv.DictWriter(fout, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)

    with open(args.oov_output, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["token", "frequency", "example_raw_name"])
        for tok, freq in oov_counter.most_common():
            writer.writerow([tok, freq, oov_examples.get(tok, "")])

    print(f"processed_rows={n_rows} abbr_expanded={n_abbr} oov_unique_tokens={len(oov_counter)} "
          f"empty_raw_name={n_empty_raw_name} base_name_fallback={n_base_fallback} "
          f"fused_attr_split={n_fused} brand_stripped={n_brand} component_sets={n_set}", file=sys.stderr)
    if n_rows > 0 and n_empty_raw_name == n_rows:
        print(f"ERROR: 모든 행에서 원시상품명을 찾지 못했습니다. 입력 CSV 컬럼명이 "
              f"{RAW_NAME_KEYS} 중 어느 것과도 일치하지 않습니다. 실제 컬럼: "
              f"{list(csv.reader(open(args.input, encoding='utf-8-sig')))[0]}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
