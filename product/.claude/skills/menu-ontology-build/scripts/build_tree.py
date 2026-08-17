#!/usr/bin/env python3
"""엔티티 클러스터로부터 대분류>중분류>품목 3단계 트리를 만들어 product_ontology.json에 채운다.

분류 근거는 ontology의 `category_mapping`에 데이터로 들어 있다(코드에 하드코딩하지 않는다):
  1. item_rules  — normalized_base_name에 대한 정규식 규칙. 순서대로 첫 매칭이 이긴다.
  2. chip_overrides — 업종 칩 -> (대분류, 중분류) 명시 매핑.
  3. item_rules를 칩 텍스트에 적용 (칩 이름 자체가 메뉴명인 경우: "돈까스", "떡볶이" 등)
  4. 어느 것도 안 걸리면 기타>미분류

업종 칩은 **매장** 단위라 메뉴와 어긋난다(도시락집에서 파는 아메리카노). 그래서 메뉴명 규칙이 1차이고
칩은 폴백이다. 규칙을 고치려면 이 파일이 아니라 product_ontology.json의 category_mapping을 고친다.
"""
import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict

UNCLASSIFIED = ("기타", "미분류")


def load_clusters(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def compile_rules(mapping):
    return [(re.compile(pat), major, minor) for pat, major, minor in mapping.get("item_rules", [])]


def resolve(base_name, chips, rules, chip_overrides, head_rules=(), is_sub_cluster=False, member_chips=None):
    """(대분류, 중분류, 판정근거)를 돌려준다.

    재분류된 sub-cluster(`c0006-1`)는 메뉴명 규칙을 **건너뛴다**. 맥락 의존 품목은 정의상
    이름이 같고 맥락만 다르므로("우동"), 이름 규칙을 먼저 태우면 세 조각이 다시 한 노드로
    합쳐져 재분류가 무효가 된다. 이 경우에만 업종 칩이 1차 근거다.
    """
    item_minor = None
    # 1) 최장 접미 우선 — 이름이 무엇으로 끝나는가가 품목 정체성이다.
    #    '참치김밥'을 참치(일식) 규칙에 먼저 걸리게 두면 김밥 계열이 대분류 3개로 흩어진다.
    for suffix, major, minor in head_rules:
        if not base_name.endswith(suffix):
            continue
        if major and not is_sub_cluster:
            return major, minor, f"head_noun:{suffix}"
        # 대분류가 null인 접미(볶음밥·우동)는 업종 칩으로 정하고 중분류만 고정한다.
        item_minor = minor
        break
    for rex, major, minor in rules:
        if rex.search(base_name):
            if not is_sub_cluster and item_minor is None:
                return major, minor, "item_rule"
            # sub-cluster는 대분류만 업종에서 받고 중분류는 메뉴 성격을 따른다 —
            # 중식 우동을 매장 칩 그대로 "돈까스·카레"에 넣으면 트리가 어색해진다.
            # 단 접미 규칙이 이미 중분류를 정했으면 그것이 우선이다 — 덮어쓰면 "족발볶음밥"이
            # 족발 중분류로 가서 볶음밥 계열이 흩어진다.
            if item_minor is None:
                item_minor = minor
            break
    # 업종 칩은 행마다 다르므로 **다수결**로 정한다. 첫 칩 하나로 정하면 6개 매장에 걸친
    # "김치볶음밥"이 어쩌다 앞에 온 브런치 매장 때문에 양식으로 가버린다.
    votes = Counter()
    detail = {}
    for row_chips in member_chips or [chips]:
        for chip in row_chips:
            if chip in chip_overrides:
                mj, mi = chip_overrides[chip]
                votes[mj] += 1
                detail.setdefault(mj, (mi, f"chip_override:{chip}"))
                break
            hit = next(((mj, mi) for rex, mj, mi in rules if rex.search(chip)), None)
            if hit:
                votes[hit[0]] += 1
                detail.setdefault(hit[0], (hit[1], f"chip_rule:{chip}"))
                break
    if votes:
        major = votes.most_common(1)[0][0]
        minor, source = detail[major]
        return major, item_minor or minor, source
    return UNCLASSIFIED[0], item_minor or UNCLASSIFIED[1], "unresolved"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--clusters", required=True, help="entity_clusters.csv (재분류까지 끝난 상태여야 함)")
    ap.add_argument("--ontology", required=True, help="product_ontology.json (category_mapping 필요, tree를 덮어씀)")
    ap.add_argument("--report", required=True, help="클러스터별 배치 결과 CSV")
    args = ap.parse_args()

    with open(args.ontology, "r", encoding="utf-8") as f:
        ontology = json.load(f)
    mapping = ontology.get("category_mapping")
    if not mapping:
        print("ERROR: product_ontology.json에 category_mapping이 없습니다. Phase B 선행 작업이 필요합니다.",
              file=sys.stderr)
        sys.exit(1)
    rules = compile_rules(mapping)
    chip_overrides = mapping.get("chip_overrides", {})
    # 접미 규칙은 긴 것부터 — "볶음밥"이 "밥"보다 먼저 걸려야 한다.
    head_rules = sorted(mapping.get("head_noun_rules", []), key=lambda r: -len(r[0]))

    rows = load_clusters(args.clusters)
    clusters = defaultdict(list)
    for r in rows:
        clusters[r["cluster_id"]].append(r)

    tree = {}
    report = []
    source_counter = Counter()
    seen_cluster_of_node = {}

    for cid in sorted(clusters):
        members = clusters[cid]
        base_name = members[0]["normalized_base_name"]
        chips = []
        for m in members:
            for chip in m["category"].replace(">", ",").split(","):
                chip = chip.strip()
                if chip and chip not in chips:
                    chips.append(chip)

        # 맥락 의존 재분류(-1/-2)만 메뉴명 규칙을 건너뛴다. distinguishing 분리(-s1)는
        # 이름이 같은 같은 품목이므로 평소대로 메뉴명 규칙을 태운다.
        is_sub = bool(re.search(r"-\d+(-s\d+)?$", cid))
        member_chips = [[c.strip() for c in m["category"].replace(">", ",").split(",") if c.strip()]
                        for m in members]
        major, minor, source = resolve(base_name, chips, rules, chip_overrides, head_rules, is_sub,
                                       member_chips)
        source_counter[source.split(":")[0]] += 1

        observed = defaultdict(set)
        for m in members:
            for k, v in json.loads(m["attributes_json"] or "{}").items():
                observed[k].add(v)

        node = tree.setdefault(major, {}).setdefault(minor, {}).setdefault(base_name, {
            "cluster_ids": [], "applicable_attributes": [], "observed_values": {}, "row_count": 0,
        })
        if cid not in node["cluster_ids"]:
            node["cluster_ids"].append(cid)
        node["row_count"] += len(members)
        for k, vs in observed.items():
            merged = set(node["observed_values"].get(k, [])) | vs
            node["observed_values"][k] = sorted(merged)
        node["applicable_attributes"] = sorted(node["observed_values"])
        # 재분류로 갈라진 sub-cluster(c0001-1)는 왜 따로 있는지 남긴다
        if is_sub:
            node["notes"] = (f"맥락 의존 품목 '{base_name}'에서 업종 대분류 기준으로 분리된 sub-cluster "
                             f"({cid}). 다른 대분류의 같은 이름 노드와 원재료는 같지만 상품이 다르다.")

        prev = seen_cluster_of_node.get(base_name)
        if prev and prev != (major, minor) and not is_sub:
            report.append({"cluster_id": cid, "base_name": base_name, "major": major, "minor": minor,
                           "source": source, "rows": len(members),
                           "warning": f"같은 품목명이 {prev}에도 배치됨"})
        else:
            seen_cluster_of_node[base_name] = (major, minor)
            report.append({"cluster_id": cid, "base_name": base_name, "major": major, "minor": minor,
                           "source": source, "rows": len(members), "warning": ""})

    ontology["tree"] = tree
    with open(args.ontology, "w", encoding="utf-8") as f:
        json.dump(ontology, f, ensure_ascii=False, indent=2)

    with open(args.report, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["cluster_id", "base_name", "major", "minor", "source", "rows", "warning"])
        w.writeheader()
        w.writerows(report)

    n_items = sum(len(items) for minors in tree.values() for items in minors.values())
    n_minor = sum(len(minors) for minors in tree.values())
    print(f"major={len(tree)} minor={n_minor} items={n_items} clusters={len(clusters)}", file=sys.stderr)
    print("resolution: " + " ".join(f"{k}={v}" for k, v in source_counter.most_common()), file=sys.stderr)


if __name__ == "__main__":
    main()
