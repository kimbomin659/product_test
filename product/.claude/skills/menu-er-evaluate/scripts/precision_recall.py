#!/usr/bin/env python3
"""골드셋(_workspace/gold_pairs.csv) 대비 현재 클러스터링 결과의 정밀도/재현율 근사치를 계산한다.

골드셋에 라벨된 쌍(표본)에 대해서만 계산되는 근사치이며, 전체 모집단 지표가 아니다.
"""
import argparse
import csv
import sys


def load_cluster_map(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return {int(r["row_id"]): r["cluster_id"] for r in rows}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gold", required=True, help="id_a,id_b,verdict(same/different) 컬럼 포함 CSV")
    ap.add_argument("--clusters", required=True, help="clustering.py 출력 entity_clusters.csv")
    args = ap.parse_args()

    cluster_map = load_cluster_map(args.clusters)

    with open(args.gold, "r", encoding="utf-8-sig", newline="") as f:
        gold_rows = [r for r in csv.DictReader(f) if r.get("verdict", "").strip()]

    tp = fp = fn = tn = 0
    for r in gold_rows:
        id_a, id_b = int(r["id_a"]), int(r["id_b"])
        gold_same = r["verdict"].strip().lower() == "same"
        pred_same = cluster_map.get(id_a) == cluster_map.get(id_b)
        if pred_same and gold_same:
            tp += 1
        elif pred_same and not gold_same:
            fp += 1
        elif not pred_same and gold_same:
            fn += 1
        else:
            tn += 1

    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None

    print(f"gold_labeled_pairs={len(gold_rows)} tp={tp} fp={fp} fn={fn} tn={tn}", file=sys.stderr)
    print(f"precision_est={precision if precision is not None else 'NA'}")
    print(f"recall_est={recall if recall is not None else 'NA'}")


if __name__ == "__main__":
    main()
