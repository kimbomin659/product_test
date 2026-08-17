#!/usr/bin/env python3
"""정규명 코퍼스에서 노이즈·속성 분류 규칙 후보를 발굴하고 파급을 시뮬레이션한다.

발굴 원리는 하나다 — **어떤 조각을 떼면 남는 것이 품목다운가**. 품목다움은 관측 여부가 아니라
품목사전·머리명사·품목핵으로 판정한다(관측만 보면 이 데이터에 단독으로 안 나온 품목을 영영
인정하지 못한다).

이 스크립트는 제안만 한다. 적용은 ontology-builder와 dict-curator가 판단한다 — 규칙 하나가
수천 행을 바꾸고, 지금까지의 사고 대부분이 "좋아 보이는 규칙을 검증 없이 적용한 것"이었다.
"""
import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict

MIN_SURFACE = 2      # 1글자 표면형은 품목을 파괴한다("생"선까스 -> "선카츠")
MIN_REST = 2


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def registered_surfaces(ontology, foreign, for_wiring_check=False):
    """이미 등록돼 있어 다시 제안할 필요가 없는 표면형 전체.

    for_wiring_check=True면 **분리 대상 어휘만** 돌려준다. 사전의 canonical(모듬·돈까스)은
    표기를 통일하는 기준일 뿐 떼어낼 수식어가 아니므로, 미동작 판정에서 제외해야 한다 —
    포함하면 "'모듬'이 등록됐는데 모듬초밥에서 안 떨어진다"는 오탐이 나온다.
    """
    done = set(ontology.get("noise_modifiers", {}))
    for spec in ontology.get("attribute_schema", {}).values():
        done |= set(spec.get("fused_only_forms") or {})
        done |= set(spec.get("surface_forms") or {})
        done |= set(spec.get("values") or [])
        for forms in (spec.get("base_scoped_forms") or {}).values():
            done |= set(forms)
    for entry in foreign.get("entries", []):
        if for_wiring_check:
            continue                      # 표기 통일 어휘는 분리 대상이 아니다
        done |= {entry["canonical"], *entry.get("variants", [])}
    return done


def learn_token_vocab(rows):
    """원문의 띄어쓰기에서 실제 토큰 경계를 학습한다.

    정규명은 공백을 지운 상태라 아무 위치에서나 자를 수 있고, 그러면 "리코타바질파스타"를
    "리코"+"타바질파스타"로 쪼개는 헛수고가 나온다. 원문에는 사람이 띄어 쓴 흔적이 남아 있으므로,
    **원문에서 단독 토큰으로 등장한 적이 있는 표면형만** 후보로 인정한다.
    """
    vocab = Counter()
    for r in rows:
        for tok in re.split(r"[\s()\[\],./+&]+", r.get("raw_name", "")):
            tok = tok.strip()
            if len(tok) >= MIN_SURFACE and re.fullmatch(r"[가-힣A-Za-z0-9]+", tok):
                vocab[tok] += 1
    return vocab


def build_itemlike(ontology, observed):
    heads = sorted((h[0] for h in ontology.get("category_mapping", {}).get("head_noun_rules", [])),
                   key=len, reverse=True)
    dictionary = set(ontology.get("item_dictionary", {}).get("items", []))
    completion = set(ontology.get("head_completion", {}))

    def itemlike(rest):
        if len(rest) < MIN_REST or not re.search(r"[가-힣]", rest):
            return False
        if rest in dictionary or rest in observed or rest in completion:
            return True
        return any(rest.endswith(h) for h in heads)
    return itemlike, set(heads)


def risk_of(surface, rest_samples, ontology, heads, protected):
    """후보의 위험도. 지금까지 실제로 사고를 낸 패턴을 기준으로 매긴다."""
    reasons = []
    cores = ontology.get("item_core_modifiers", {})
    ing_heads = set(ontology.get("ingredient_core_heads", []))
    if any(r in protected for r in rest_samples):
        reasons.append("보호 목록 이름이 결과로 나옴")
    if any(r in heads for r in rest_samples):
        # "로제파스타"->"파스타"처럼 머리명사만 남기는 절단은 품목핵을 침범할 수 있다
        reasons.append("머리명사만 남는 절단 포함(품목핵 침범 가능)")
    if any(r in ing_heads for r in rest_samples):
        reasons.append("정식·구이류만 남아 의미 소실 가능")
    for head, mods in cores.items():
        if surface in mods:
            reasons.append(f"'{head}'의 품목핵 수식어")
            break
    if len(surface) <= 2:
        reasons.append("짧은 표면형(오분해 위험)")
    level = "high" if len(reasons) >= 2 else ("medium" if reasons else "low")
    return level, "; ".join(reasons) or "-"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--clusters", required=True)
    ap.add_argument("--ontology", required=True)
    ap.add_argument("--foreign-dict", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--exclude", help="이전 후보 CSV — 이미 제안한 표면형은 다시 내지 않는다")
    ap.add_argument("--top", type=int, default=30, help="영향 품목 수 상위 N건만 제안")
    ap.add_argument("--min-items", type=int, default=2, help="이 수 미만에 걸리는 후보는 버린다")
    args = ap.parse_args()

    ontology = load_json(args.ontology)
    foreign = load_json(args.foreign_dict)
    with open(args.clusters, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    rows_of = defaultdict(int)
    for r in rows:
        rows_of[r["normalized_base_name"]] += 1
    observed = set(rows_of)
    itemlike, heads = build_itemlike(ontology, observed)
    token_vocab = learn_token_vocab(rows)
    protected = set(ontology.get("protected_base_names", []))
    done = registered_surfaces(ontology, foreign)
    seen_before = set()
    if args.exclude:
        try:
            with open(args.exclude, "r", encoding="utf-8-sig", newline="") as f:
                seen_before = {r["surface"] for r in csv.DictReader(f)}
        except OSError:
            pass

    # 접두를 떼서 남는 것이 품목다우면 그 접두는 수식어 후보다.
    cand_items = defaultdict(list)
    for name in observed:
        if name in protected:
            continue
        for i in range(MIN_SURFACE, len(name) - MIN_REST + 1):
            surface, rest = name[:i], name[i:]
            if surface in done or surface in seen_before:
                continue
            # 원문에서 단독 토큰으로 쓰인 적 없는 조각은 형태소가 아니다("리코", "돈코").
            if token_vocab[surface] < 2:
                continue
            if itemlike(rest):
                cand_items[surface].append((name, rest))
                break

    report = []
    for surface, pairs in cand_items.items():
        if len(pairs) < args.min_items:
            continue
        rests = [r for _, r in pairs]
        level, why = risk_of(surface, rests, ontology, heads, protected)
        good = "; ".join(f"{b}->{a}" for b, a in pairs[:3])
        bad = "; ".join(f"{b}->{a}" for b, a in pairs if a in heads or a in protected)[:120] or "-"
        rec = "reject" if level == "high" else ("scoped" if level == "medium" else "adopt")
        report.append({
            "rule_type": "attribute",
            "surface": surface,
            "proposed_axis": "재료/조리스타일 중 판단 필요",
            "affected_items": len(pairs),
            "affected_rows": sum(rows_of[b] for b, _ in pairs),
            "examples_good": good,
            "examples_bad": bad,
            "risk": f"{level}: {why}",
            "recommendation": rec,
        })

    # 등록됐는데 동작하지 않는 것 — 어휘 문제가 아니라 배선 문제다
    for surface in sorted(registered_surfaces(ontology, foreign, for_wiring_check=True)):
        if len(surface) < MIN_SURFACE:
            continue
        # ingredient_core_heads(정식·찌개·전골 등)는 앞의 재료가 품목의 일부라 **의도적으로**
        # 안 떼는 것이다. 이걸 미동작으로 세면 "김치찌개에서 김치가 안 떨어진다"는 오탐이 난다.
        ing_core = set(ontology.get("ingredient_core_heads", []))
        stuck = [n for n in observed
                 if n.startswith(surface) and n != surface
                 and n[len(surface):] not in ing_core
                 and itemlike(n[len(surface):])]
        if len(stuck) >= args.min_items:
            report.append({
                "rule_type": "wiring_gap",
                "surface": surface,
                "proposed_axis": "등록됨(미동작)",
                "affected_items": len(stuck),
                "affected_rows": sum(rows_of[n] for n in stuck),
                "examples_good": "; ".join(stuck[:3]),
                "examples_bad": "-",
                "risk": "low: 어휘는 이미 있으나 분리되지 않음 — normalizer 배선 확인 필요",
                "recommendation": "adopt",
            })

    report.sort(key=lambda r: (-r["affected_items"], r["surface"]))
    truncated = max(0, len(report) - args.top)
    report = report[: args.top]

    with open(args.output, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["rule_type", "surface", "proposed_axis", "affected_items",
                                          "affected_rows", "examples_good", "examples_bad",
                                          "risk", "recommendation"])
        w.writeheader()
        w.writerows(report)

    kinds = Counter(r["rule_type"] for r in report)
    recs = Counter(r["recommendation"] for r in report)
    print(f"candidates={len(report)} {dict(kinds)} recommendation={dict(recs)}", file=sys.stderr)
    if truncated:
        print(f"NOTE: 영향 품목 수 상위 {args.top}건만 제안했다. {truncated}건을 잘랐다.", file=sys.stderr)


if __name__ == "__main__":
    main()
