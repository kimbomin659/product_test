#!/usr/bin/env python3
"""골드셋 판정용 후보쌍을 샘플링한다. threshold 근접 쌍(가장 판정이 어려운 경계 사례)을 우선한다."""
import argparse
import csv
import random


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--scored-pairs", required=True)
    ap.add_argument("--threshold", type=float, required=True)
    ap.add_argument("--band", type=float, default=0.15, help="threshold ± band 범위를 경계 사례로 간주")
    ap.add_argument("--n-boundary", type=int, default=20)
    ap.add_argument("--n-random", type=int, default=10, help="threshold 밖에서도 무작위 검증용 샘플")
    ap.add_argument("--exclude-ids", default="", help="이미 골드셋에 포함된 pair_id(id_a:id_b) 콤마구분 목록")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    random.seed(args.seed)
    exclude = set(args.exclude_ids.split(",")) if args.exclude_ids else set()

    with open(args.scored_pairs, "r", encoding="utf-8-sig", newline="") as f:
        pairs = list(csv.DictReader(f))

    def pair_key(p):
        return f"{p['id_a']}:{p['id_b']}"

    pairs = [p for p in pairs if pair_key(p) not in exclude]

    boundary = [p for p in pairs if abs(float(p["ensemble_score"]) - args.threshold) <= args.band]
    rest = [p for p in pairs if abs(float(p["ensemble_score"]) - args.threshold) > args.band]

    random.shuffle(boundary)
    random.shuffle(rest)

    sample = boundary[:args.n_boundary] + rest[:args.n_random]

    with open(args.output, "w", encoding="utf-8-sig", newline="") as f:
        fieldnames = list(sample[0].keys()) + ["verdict", "rationale"] if sample else [
            "id_a", "id_b", "raw_a", "raw_b", "base_name_a", "base_name_b",
            "ensemble_score", "verdict", "rationale",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for p in sample:
            p["verdict"] = ""
            p["rationale"] = ""
            writer.writerow(p)

    print(f"sampled={len(sample)} (boundary={len(boundary[:args.n_boundary])}, "
          f"random={len(rest[:args.n_random])}) -> {args.output}")


if __name__ == "__main__":
    main()
