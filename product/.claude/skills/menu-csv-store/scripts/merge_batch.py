#!/usr/bin/env python3
"""신규 수집 배치 CSV를 기존 데이터셋에 병합한다. 중복은 건너뛰고 신규만 **맨 뒤에** append한다.

행 순서를 절대 바꾸지 않는 것이 이 스크립트의 핵심 제약이다. 골드셋(gold_pairs.csv)이 행 인덱스로
페어를 참조하므로, 중간 삽입이나 정렬이 일어나면 지금까지 쌓은 정밀도/재현율 판정이 통째로
엉뚱한 메뉴를 가리키게 된다. 그래서 기존 행은 읽은 순서 그대로 다시 쓰고 신규만 뒤에 붙인다.

dedup 키는 menu-csv-store 스킬 규약을 따른다: (지역, 매장명, 메뉴명).
배치에 `가격` 같은 새 컬럼이 있으면 데이터셋에 컬럼을 추가하고 기존 행은 빈 값으로 채운다.
"""
import argparse
import csv
import os
import sys

REQUIRED = ["지역", "매장명", "업종", "메뉴명"]
DEDUP_KEYS = ("지역", "매장명", "메뉴명")


def read_csv(path):
    if not os.path.exists(path):
        return [], []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        return list(reader), list(reader.fieldnames or [])


def key_of(row):
    return tuple((row.get(k) or "").strip() for k in DEDUP_KEYS)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--batch", required=True, help="신규 수집 배치 CSV")
    ap.add_argument("--dataset", default="data/naver_menu_dataset.csv")
    ap.add_argument("--manifest", default="data/raw/_manifest.csv")
    ap.add_argument("--rejected", default="_workspace/entity_resolution/merge_rejected.csv")
    ap.add_argument("--batch-label", default="", help="이력에 남길 배치 이름(기본: 파일명)")
    ap.add_argument("--dry-run", action="store_true", help="쓰지 않고 결과만 보고")
    args = ap.parse_args()

    batch_rows, batch_cols = read_csv(args.batch)
    if not batch_rows:
        print(f"ERROR: {args.batch} 에 데이터 행이 없습니다.", file=sys.stderr)
        sys.exit(1)
    missing = [c for c in REQUIRED if c not in batch_cols]
    if missing:
        print(f"ERROR: 필수 컬럼 누락 {missing}. 배치 헤더={batch_cols}", file=sys.stderr)
        sys.exit(1)

    existing, existing_cols = read_csv(args.dataset)
    fieldnames = existing_cols or REQUIRED
    added_cols = [c for c in batch_cols if c not in fieldnames]
    fieldnames = fieldnames + added_cols

    seen = {key_of(r) for r in existing}
    new_rows, dup_rows, bad_rows = [], [], []
    for r in batch_rows:
        if any(not (r.get(c) or "").strip() for c in REQUIRED):
            bad_rows.append({**r, "_사유": "필수 컬럼에 빈 값"})
            continue
        k = key_of(r)
        if k in seen:
            dup_rows.append(r)
            continue
        seen.add(k)
        new_rows.append(r)

    print(f"배치 {len(batch_rows)}행 -> 신규 {len(new_rows)} / 중복 {len(dup_rows)} / 거부 {len(bad_rows)}")
    if added_cols:
        print(f"신규 컬럼 추가: {added_cols} (기존 {len(existing)}행은 빈 값)")
    print(f"데이터셋 {len(existing)} -> {len(existing) + len(new_rows)}행")
    if args.dry_run:
        print("(dry-run: 아무것도 쓰지 않았습니다)")
        return

    with open(args.dataset, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for r in existing:          # 기존 행은 순서 그대로 — 골드셋 행 인덱스 보존
            w.writerow({c: r.get(c, "") for c in fieldnames})
        for r in new_rows:          # 신규는 언제나 맨 뒤
            w.writerow({c: r.get(c, "") for c in fieldnames})

    if bad_rows:
        os.makedirs(os.path.dirname(args.rejected) or ".", exist_ok=True)
        with open(args.rejected, "a", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(bad_rows[0].keys()))
            if f.tell() == 0:
                w.writeheader()
            w.writerows(bad_rows)

    os.makedirs(os.path.dirname(args.manifest) or ".", exist_ok=True)
    exists = os.path.exists(args.manifest)
    with open(args.manifest, "a", encoding="utf-8" if exists else "utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["batch", "batch_rows", "added", "duplicate",
                                          "rejected", "dataset_rows_after", "new_columns"])
        if not exists:
            w.writeheader()
        w.writerow({
            "batch": args.batch_label or os.path.basename(args.batch),
            "batch_rows": len(batch_rows), "added": len(new_rows),
            "duplicate": len(dup_rows), "rejected": len(bad_rows),
            "dataset_rows_after": len(existing) + len(new_rows),
            "new_columns": ",".join(added_cols),
        })
    print(f"이력 기록: {args.manifest}")


if __name__ == "__main__":
    main()
