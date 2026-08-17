#!/usr/bin/env python3
"""_workspace/metrics_log.csv에 이터레이션 지표 한 행을 append한다. 헤더가 없으면 생성한다."""
import argparse
import csv
import os
from datetime import datetime, timezone

FIELDS = [
    "iteration", "timestamp", "rule_version", "blocking_key_version", "similarity_weights",
    "cluster_threshold", "foreign_dict_count", "abbr_dict_count", "n_clusters",
    "avg_cluster_size", "ontology_node_count", "attribute_coverage", "precision_est",
    "recall_est", "gold_set_size", "notes",
]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--log-path", required=True)
    for field in FIELDS:
        if field in ("iteration", "timestamp"):
            continue
        ap.add_argument(f"--{field.replace('_', '-')}", default="")
    args = ap.parse_args()

    row = {f: getattr(args, f) for f in FIELDS if f not in ("iteration", "timestamp")}
    row["timestamp"] = datetime.now(timezone.utc).isoformat()

    file_exists = os.path.exists(args.log_path)
    next_iteration = 1
    if file_exists:
        with open(args.log_path, "r", encoding="utf-8-sig", newline="") as f:
            existing = list(csv.DictReader(f))
        if existing:
            next_iteration = int(existing[-1]["iteration"]) + 1
    row["iteration"] = next_iteration

    # BOM은 파일 생성 시 한 번만 쓴다. append 모드에서 utf-8-sig를 쓰면 매 행 앞에 BOM이 끼어든다.
    # (BOM이 없으면 엑셀이 UTF-8 CSV를 CP949로 읽어 한글이 깨진다.)
    with open(args.log_path, "a", encoding="utf-8" if file_exists else "utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        if not file_exists:
            writer.writeheader()
        writer.writerow(row)

    print(f"logged iteration={next_iteration} to {args.log_path}")


if __name__ == "__main__":
    main()
