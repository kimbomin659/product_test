#!/usr/bin/env python3
"""주재료형(맥락 의존) 품목으로 플래그된 클러스터를 업종 대분류 기준으로 재분류한다.

Ontology Builder가 product_ontology.json의 context_dependent_items에 등록한 품목만
대상으로 한다 — 나머지 클러스터는 손대지 않는다. "차돌박이"처럼 표기는 같지만
마라탕집(재료)과 소고기집(구이 메뉴)에서 실제로는 다른 상품을 가리키는 경우, 같은
문자열이라 1단계 클러스터링에서는 하나로 병합되므로 이 스크립트가 원본 업종
대분류로 다시 나눈다.
"""
import argparse
import csv
import re
from collections import defaultdict


def build_major_resolver(ontology):
    """업종 칩 -> 대분류 해석기. ontology의 category_mapping이 있으면 그것을 쓴다.

    첫 칩을 그대로 대분류로 쓰면 "짜장면"과 "중식당"이 서로 다른 대분류로 취급되어
    한 품목이 불필요하게 4조각으로 갈린다. category_mapping(Phase B 산출)은 칩 171종을
    대분류 11종으로 접으므로, 재분류가 의미 있는 경계(중식 vs 일식)에서만 일어난다.
    매핑이 없는 초기 이터레이션에서는 기존 동작(첫 칩)으로 폴백한다.
    """
    mapping = (ontology or {}).get("category_mapping")
    if not mapping:
        return None
    rules = [(re.compile(pat), major) for pat, major, _ in mapping.get("item_rules", [])]
    overrides = mapping.get("chip_overrides", {})

    def resolve(chip):
        if chip in overrides:
            return overrides[chip][0]
        for rex, major in rules:
            if rex.search(chip):
                return major
        return None
    return resolve


def category_major(category, resolver=None):
    """업종 태그를 대분류로 접는다 (">"과 "," 구분자 모두 지원).

    resolver가 주어지면 칩들을 순서대로 훑어 첫 번째로 해석되는 대분류를 쓰고,
    없으면 첫 세그먼트를 근사치로 쓴다 — 실제 naver-menu-harness 산출물은 ">" 계층이
    아니라 쉼표로 이어붙인 네이버 카테고리 칩 목록이라 이렇게 맞춘다.
    """
    if not category:
        return "미분류"
    sep = ">" if ">" in category else ","
    chips = [c.strip() for c in category.split(sep) if c.strip()]
    if not chips:
        return "미분류"
    if resolver:
        for chip in chips:
            major = resolver(chip)
            if major:
                return major
    return chips[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--clusters", required=True, help="entity_clusters.csv (덮어쓸 대상)")
    ap.add_argument("--ontology", required=True, help="product_ontology.json (context_dependent_items)")
    ap.add_argument("--output", required=True, help="갱신된 entity_clusters.csv 출력 경로")
    ap.add_argument("--report", required=True)
    args = ap.parse_args()

    import json
    with open(args.ontology, "r", encoding="utf-8") as f:
        ontology = json.load(f)
    flagged = ontology.get("context_dependent_items", {})
    resolver = build_major_resolver(ontology)

    with open(args.clusters, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    by_cluster = defaultdict(list)
    for r in rows:
        by_cluster[r["cluster_id"]].append(r)

    report_rows = []
    for cid, members in list(by_cluster.items()):
        base_names = {m.get("normalized_base_name", "") for m in members}
        matched_key = next((k for k in flagged if k in base_names), None)
        if not matched_key:
            continue

        groups = defaultdict(list)
        for m in members:
            groups[category_major(m.get("category", ""), resolver)].append(m)

        if len(groups) <= 1:
            report_rows.append({
                "original_cluster_id": cid, "matched_item": matched_key,
                "n_sub_clusters": 1, "sub_cluster_detail": "단일 대분류만 관측, 재분류 없음",
            })
            continue

        for idx, (cat, sub_members) in enumerate(sorted(groups.items()), start=1):
            new_cid = f"{cid}-{idx}"
            for m in sub_members:
                m["cluster_id"] = new_cid
        report_rows.append({
            "original_cluster_id": cid, "matched_item": matched_key,
            "n_sub_clusters": len(groups),
            "sub_cluster_detail": "; ".join(f"{cid}-{i}={c}({len(g)}건)"
                                             for i, (c, g) in enumerate(sorted(groups.items()), start=1)),
        })

    with open(args.output, "w", encoding="utf-8-sig", newline="") as f:
        fieldnames = list(rows[0].keys()) if rows else [
            "cluster_id", "row_id", "store_name", "raw_name",
            "normalized_base_name", "attributes_json", "category",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow(r)

    with open(args.report, "w", encoding="utf-8-sig", newline="") as f:
        fieldnames = ["original_cluster_id", "matched_item", "n_sub_clusters", "sub_cluster_detail"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in report_rows:
            writer.writerow(r)

    n_split = sum(1 for r in report_rows if r["n_sub_clusters"] > 1)
    print(f"flagged_items={len(flagged)} clusters_matched={len(report_rows)} clusters_split={n_split}")


if __name__ == "__main__":
    main()
