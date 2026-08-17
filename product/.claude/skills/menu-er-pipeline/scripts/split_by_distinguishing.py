#!/usr/bin/env python3
"""`distinguishing: true`인 속성값이 다르면 같은 클러스터를 나눈다.

`distinguishing` 플래그는 "이 속성값이 다르면 다른 상품"이라는 계약인데, 정규화가 속성을
base_name에서 빼고 클러스터링은 base_name만 보기 때문에 그동안 계약이 코드에 반영되지 않았다.
이 스크립트가 그 연결을 담당한다 — 어떤 축을 분리 기준으로 쓸지는 코드가 아니라
product_ontology.json의 attribute_schema가 정한다.

sub-cluster id는 `{원본}-s{n}`이다. 맥락 의존 품목 재분류(reclassify_flagged.py)가 붙이는
`{원본}-{n}`과 구분되므로, 두 단계를 이어서 돌려도 유래를 잃지 않는다
(`c0006-2-s1` = 맥락 의존으로 갈린 뒤 제공구성으로 다시 갈린 것).
"""
import argparse
import csv
import json
from collections import defaultdict


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--clusters", required=True, help="entity_clusters.csv")
    ap.add_argument("--ontology", required=True, help="product_ontology.json (attribute_schema)")
    ap.add_argument("--output", required=True)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()

    with open(args.ontology, "r", encoding="utf-8") as f:
        ontology = json.load(f)
    # default_value가 있으면 미표기를 그 값으로 채운다 — 없으면 "제육볶음(단품)" 1행과 표기 없는
    # 5행이 서로 다른 그룹이 되어, 같은 것을 표기 유무만으로 쪼개는 분리가 생긴다.
    axes = [(name, spec.get("default_value", ""))
            for name, spec in ontology.get("attribute_schema", {}).items()
            if spec.get("distinguishing")]

    with open(args.clusters, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    by_cluster = defaultdict(list)
    for r in rows:
        by_cluster[r["cluster_id"]].append(r)

    report = []
    n_split = 0
    for cid, members in list(by_cluster.items()):
        groups = defaultdict(list)
        for m in members:
            attributes = json.loads(m.get("attributes_json") or "{}")
            groups[tuple(attributes.get(a) or default for a, default in axes)].append(m)
        if len(groups) <= 1:
            continue
        # 빈 값(속성 미표기) 그룹이 원본 id를 유지하게 정렬한다 — 다수인 쪽이 보통 기본형이다.
        ordered = sorted(groups.items(), key=lambda kv: (sum(1 for v in kv[0] if v), kv[0]))
        for idx, (key, sub_members) in enumerate(ordered):
            if idx == 0:
                continue
            for m in sub_members:
                m["cluster_id"] = f"{cid}-s{idx}"
        n_split += 1
        report.append({
            "original_cluster_id": cid,
            "base_name": members[0].get("normalized_base_name", ""),
            "axes": ",".join(a for a, _ in axes),
            "n_sub_clusters": len(ordered),
            "detail": "; ".join(
                f"{cid if i == 0 else f'{cid}-s{i}'}={'/'.join(v or '-' for v in k)}({len(g)}건)"
                for i, (k, g) in enumerate(ordered)),
        })

    with open(args.output, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    with open(args.report, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["original_cluster_id", "base_name", "axes", "n_sub_clusters", "detail"])
        writer.writeheader()
        writer.writerows(report)

    total = len({r["cluster_id"] for r in rows})
    print(f"axes={[a for a, _ in axes]} clusters_split={n_split} clusters_total={total}")


if __name__ == "__main__":
    main()
