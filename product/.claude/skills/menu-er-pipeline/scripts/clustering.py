#!/usr/bin/env python3
"""스코어링된 후보쌍으로부터 엔티티 클러스터를 형성한다 (산출물①). 순수 표준 라이브러리만 사용."""
import argparse
import csv
import sys
from collections import Counter, defaultdict


class UnionFind:
    def __init__(self, ids):
        self.parent = {i: i for i in ids}

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[ra] = rb


def connected_components(all_ids, pairs, threshold):
    uf = UnionFind(all_ids)
    for p in pairs:
        if float(p["ensemble_score"]) >= threshold:
            uf.union(int(p["id_a"]), int(p["id_b"]))
    groups = defaultdict(list)
    for i in all_ids:
        groups[uf.find(i)].append(i)
    return list(groups.values())


def correlation_clustering_pivot(all_ids, pairs, threshold):
    """근사 correlation clustering (pivot 알고리즘, Ailon-Charikar-Newman 방식 단순화).

    양성 엣지(score>=threshold)로 이웃 그래프를 만들고, 무작위 순서로 피벗을 뽑아
    피벗과 양성 엣지로 연결된 미배정 노드를 같은 클러스터로 묶는다. connected-components보다
    잡음(약한 연쇄 연결)에 덜 민감하다.
    """
    pos_neighbors = defaultdict(set)
    for p in pairs:
        if float(p["ensemble_score"]) >= threshold:
            a, b = int(p["id_a"]), int(p["id_b"])
            pos_neighbors[a].add(b)
            pos_neighbors[b].add(a)

    unassigned = set(all_ids)
    clusters = []
    # 결정론적 재현성을 위해 id 오름차순으로 피벗 선택 (완전 무작위 대신)
    for pivot in sorted(all_ids):
        if pivot not in unassigned:
            continue
        cluster = {pivot} | (pos_neighbors[pivot] & unassigned)
        clusters.append(list(cluster))
        unassigned -= cluster
    return clusters


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--normalized", required=True, help="normalize.py 출력 CSV (전체 행, 싱글톤 포함용)")
    ap.add_argument("--scored-pairs", required=True, help="similarity.py 출력 CSV")
    ap.add_argument("--threshold", type=float, required=True)
    ap.add_argument("--method", choices=["connected", "correlation"], default="connected")
    ap.add_argument("--clusters-output", required=True)
    ap.add_argument("--stats-output", required=True)
    args = ap.parse_args()

    with open(args.normalized, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    all_ids = list(range(len(rows)))

    with open(args.scored_pairs, "r", encoding="utf-8-sig", newline="") as f:
        pairs = list(csv.DictReader(f))

    if args.method == "connected":
        groups = connected_components(all_ids, pairs, args.threshold)
    else:
        groups = correlation_clustering_pivot(all_ids, pairs, args.threshold)

    id_to_cluster = {}
    for cid, member_ids in enumerate(groups, start=1):
        cluster_id = f"c{cid:04d}"
        for i in member_ids:
            id_to_cluster[i] = cluster_id

    with open(args.clusters_output, "w", encoding="utf-8-sig", newline="") as f:
        fieldnames = ["cluster_id", "row_id", "store_name", "raw_name", "normalized_base_name",
                      "attributes_json", "category"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for i, row in enumerate(rows):
            writer.writerow({
                "cluster_id": id_to_cluster.get(i, f"c_singleton_{i:05d}"),
                "row_id": i,
                "store_name": row.get("매장명", ""),
                "raw_name": row.get("원시상품명", ""),
                "normalized_base_name": row.get("normalized_base_name", ""),
                "attributes_json": row.get("attributes_json", "{}"),
                "category": row.get("업종", ""),
            })

    cluster_sizes = defaultdict(list)
    for i, row in enumerate(rows):
        cid = id_to_cluster.get(i, f"c_singleton_{i:05d}")
        cluster_sizes[cid].append(row.get("normalized_base_name", ""))

    with open(args.stats_output, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["cluster_id", "size", "representative_base_name", "example_members"])
        for cid, names in sorted(cluster_sizes.items(), key=lambda kv: -len(kv[1])):
            most_common = Counter(names).most_common(1)[0][0] if names else ""
            examples = "; ".join(sorted(set(names))[:5])
            writer.writerow([cid, len(names), most_common, examples])

    n_clusters = len(cluster_sizes)
    avg_size = sum(len(v) for v in cluster_sizes.values()) / n_clusters if n_clusters else 0
    print(f"method={args.method} n_clusters={n_clusters} avg_cluster_size={avg_size:.2f}", file=sys.stderr)


if __name__ == "__main__":
    main()
