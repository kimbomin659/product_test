#!/usr/bin/env python3
"""동일 클러스터 안에 서로 다른 업종 대분류가 유의미하게 섞여 있는 경우를 탐지한다.

"차돌박이"처럼 표기는 같지만 마라탕집(재료)과 소고기집(구이 메뉴)처럼 맥락에 따라
다른 상품을 가리키는 주재료형 메뉴를 찾기 위한 진단 스크립트다. 여기서 찾은 후보는
자동으로 쪼개지지 않는다 — Ontology Builder가 진짜 맥락 의존 상품인지, 단순 업종
태그 노이즈인지 판단한 뒤 product_ontology.json의 context_dependent_items에 등록해야
reclassify_flagged.py가 실제로 재분류한다.
"""
import argparse
import csv
from collections import Counter, defaultdict


def category_major(category):
    """업종 태그의 첫 세그먼트를 대분류 근사치로 사용한다.

    문서화된 예시 스키마는 "대분류>중분류"(예: 한식>찌개) 계층 구분자를 쓰지만, 실제
    naver-menu-harness 산출물은 네이버 플레이스 카테고리 칩을 쉼표로 이어붙인 형태
    (예: "짜장면, 중국집")라 ">"가 없다. 둘 다 지원하도록 존재하는 구분자를 우선 사용한다.
    """
    if not category:
        return ""
    sep = ">" if ">" in category else ","
    return category.split(sep)[0].strip()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--clusters", required=True, help="clustering.py 출력 entity_clusters.csv")
    ap.add_argument("--min-count-per-category", type=int, default=2,
                     help="이 값 미만인 대분류는 노이즈(오타 태그 등)로 간주해 무시")
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    with open(args.clusters, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    by_cluster = defaultdict(list)
    for r in rows:
        by_cluster[r["cluster_id"]].append(r)

    candidates = []
    for cid, members in by_cluster.items():
        cat_counts = Counter(category_major(m.get("category", "")) for m in members)
        significant = {c: n for c, n in cat_counts.items() if n >= args.min_count_per_category and c}
        if len(significant) >= 2:
            base_names = Counter(m.get("normalized_base_name", "") for m in members)
            rep = base_names.most_common(1)[0][0]
            candidates.append({
                "cluster_id": cid,
                "representative_base_name": rep,
                "n_categories": len(significant),
                "category_breakdown": "; ".join(f"{c}:{n}" for c, n in significant.items()),
                "cluster_size": len(members),
            })

    with open(args.output, "w", encoding="utf-8-sig", newline="") as f:
        fieldnames = ["cluster_id", "representative_base_name", "n_categories",
                      "category_breakdown", "cluster_size"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for c in sorted(candidates, key=lambda c: -c["n_categories"]):
            writer.writerow(c)

    print(f"clusters_checked={len(by_cluster)} cross_category_candidates={len(candidates)}")


if __name__ == "__main__":
    main()
