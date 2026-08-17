#!/usr/bin/env python3
"""정규화된 CSV에서 블로킹 키를 생성하고 블록 내 후보쌍을 만든다. 과대 블록은 자동 재분할한다."""
import argparse
import csv
import itertools
import sys
from collections import defaultdict


def load_rows(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def blocking_key_token(base_name):
    tokens = base_name.split(" ") if base_name else []
    return tokens[0] if tokens else ""


def blocking_key_sorted_neighborhood(base_name):
    """정렬 기반 근접 비교용 키: 정규화명 자체(정렬 순서 결정용)."""
    return base_name


def secondary_key(base_name):
    tokens = base_name.split(" ") if base_name else []
    return tokens[1] if len(tokens) > 1 else f"__len{len(base_name)}"


def build_blocks(rows, key_mode, window):
    blocks = defaultdict(list)
    if key_mode == "token":
        for idx, row in enumerate(rows):
            key = blocking_key_token(row.get("normalized_base_name", ""))
            blocks[key].append(idx)
    elif key_mode == "sorted-neighborhood":
        order = sorted(range(len(rows)), key=lambda i: rows[i].get("normalized_base_name", ""))
        for pos, idx in enumerate(order):
            block_key = f"win{pos // window}"
            lo = max(0, pos - window)
            hi = min(len(order), pos + window + 1)
            blocks[block_key] = order[lo:hi]
    elif key_mode == "suffix-neighborhood":
        # 접미가 같은 변형("더치아메리카노" vs "아메리카노")은 앞 글자가 달라 일반 정렬에서 멀리
        # 떨어지므로 후보쌍조차 되지 못한다. 뒤집어서 정렬하면 같은 머리명사로 끝나는 이름들이
        # 인접해 비교 대상이 된다. token/sorted-neighborhood와 합집합으로 쓰는 보완 키다.
        order = sorted(range(len(rows)), key=lambda i: rows[i].get("normalized_base_name", "")[::-1])
        for pos, idx in enumerate(order):
            block_key = f"suf{pos // window}"
            lo = max(0, pos - window)
            hi = min(len(order), pos + window + 1)
            blocks[block_key] = order[lo:hi]
    else:
        raise ValueError(f"unknown key_mode: {key_mode}")
    return blocks


def resplit_oversized(blocks, max_block_size):
    """max_block_size를 초과하는 블록을 2차 키로 재분할한다."""
    final_blocks = {}
    resplit_events = []
    for key, idxs in blocks.items():
        if len(idxs) <= max_block_size:
            final_blocks[key] = idxs
            continue
        resplit_events.append((key, len(idxs)))
        sub = defaultdict(list)
        for idx in idxs:
            sub[key + "|" + secondary_key(_ROWS[idx].get("normalized_base_name", ""))].append(idx)
        for sub_key, sub_idxs in sub.items():
            final_blocks[sub_key] = sub_idxs
    return final_blocks, resplit_events


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", required=True, help="normalize.py 출력 CSV (normalized_base_name 컬럼 필요)")
    ap.add_argument("--key-mode", choices=["token", "sorted-neighborhood", "suffix-neighborhood"], default="token")
    ap.add_argument("--window", type=int, default=3, help="sorted-neighborhood 모드의 슬라이딩 윈도우 크기")
    ap.add_argument("--max-block-size", type=int, default=60, help="이 값을 초과하는 블록은 2차 키로 자동 재분할")
    ap.add_argument("--pairs-output", required=True)
    ap.add_argument("--stats-output", required=True)
    args = ap.parse_args()

    rows = load_rows(args.input)
    global _ROWS
    _ROWS = rows

    blocks = build_blocks(rows, args.key_mode, args.window)
    final_blocks, resplit_events = resplit_oversized(blocks, args.max_block_size)

    n_pairs = 0
    with open(args.pairs_output, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "id_a", "id_b", "raw_a", "raw_b", "base_name_a", "base_name_b", "block_key"
        ])
        seen = set()
        for key, idxs in final_blocks.items():
            for i, j in itertools.combinations(sorted(set(idxs)), 2):
                pair_key = (i, j)
                if pair_key in seen:
                    continue
                seen.add(pair_key)
                ra, rb = rows[i], rows[j]
                writer.writerow([
                    i, j, ra.get("원시상품명", ""), rb.get("원시상품명", ""),
                    ra.get("normalized_base_name", ""), rb.get("normalized_base_name", ""), key
                ])
                n_pairs += 1

    with open(args.stats_output, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["block_key", "size", "was_resplit_from"])
        resplit_sources = {k for k, _ in resplit_events}
        for key, idxs in final_blocks.items():
            parent = key.split("|")[0]
            writer.writerow([key, len(idxs), parent if parent in resplit_sources else ""])

    print(
        f"rows={len(rows)} blocks={len(final_blocks)} candidate_pairs={n_pairs} "
        f"resplit_blocks={len(resplit_events)}",
        file=sys.stderr,
    )
    if resplit_events:
        print(f"resplit_detail={resplit_events[:10]}", file=sys.stderr)


if __name__ == "__main__":
    main()
