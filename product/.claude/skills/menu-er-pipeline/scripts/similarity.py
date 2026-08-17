#!/usr/bin/env python3
"""후보쌍에 대해 문자열 유사도 신호를 앙상블해 최종 스코어를 계산한다. 순수 표준 라이브러리만 사용.

임베딩 모델(sentence-transformers 등)이 설치되어 있으면 --embedding-script 로 외부 스코어를
주입할 수 있게 열어두되, 기본값은 사전 정규화 결과에 기반한 token_jaccard를
"semantic proxy" 신호로 사용한다 (진짜 임베딩이 아님을 metrics_log에 embedding_mode로 기록할 것).
"""
import argparse
import csv
import json
import math
import sys
from collections import Counter


def char_bigrams(s):
    s = s.replace(" ", "")
    if len(s) < 2:
        return {s} if s else set()
    return {s[i:i + 2] for i in range(len(s) - 1)}


def jaccard(a, b):
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def levenshtein_ratio(s1, s2):
    if s1 == s2:
        return 1.0
    len1, len2 = len(s1), len(s2)
    if len1 == 0 or len2 == 0:
        return 0.0
    prev = list(range(len2 + 1))
    for i in range(1, len1 + 1):
        curr = [i] + [0] * len2
        for j in range(1, len2 + 1):
            cost = 0 if s1[i - 1] == s2[j - 1] else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    dist = prev[len2]
    return 1.0 - dist / max(len1, len2)


def token_jaccard(a, b):
    ta = set(a.split(" ")) if a else set()
    tb = set(b.split(" ")) if b else set()
    return jaccard(ta, tb)


def build_tfidf(corpus_tokens):
    """corpus_tokens: List[List[str]] (문서별 char-bigram 토큰). idf 딕셔너리 반환."""
    df = Counter()
    for toks in corpus_tokens:
        for t in set(toks):
            df[t] += 1
    n_docs = len(corpus_tokens)
    idf = {t: math.log((n_docs + 1) / (freq + 1)) + 1 for t, freq in df.items()}
    return idf


def tfidf_vector(toks, idf):
    tf = Counter(toks)
    vec = {t: tf[t] * idf.get(t, 0.0) for t in tf}
    norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
    return {t: v / norm for t, v in vec.items()}


def cosine(v1, v2):
    keys = set(v1) & set(v2)
    return sum(v1[k] * v2[k] for k in keys)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pairs", required=True, help="blocking.py 출력 candidate_pairs.csv")
    ap.add_argument("--weights", required=True, help="가중치 JSON (char_bigram, levenshtein, token, tfidf 키)")
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    with open(args.weights, "r", encoding="utf-8") as f:
        weights = json.load(f)

    with open(args.pairs, "r", encoding="utf-8-sig", newline="") as f:
        pairs = list(csv.DictReader(f))

    corpus_tokens = [list(char_bigrams(p["base_name_a"])) for p in pairs] + \
                    [list(char_bigrams(p["base_name_b"])) for p in pairs]
    idf = build_tfidf(corpus_tokens)

    with open(args.output, "w", encoding="utf-8-sig", newline="") as f:
        fieldnames = list(pairs[0].keys()) + [
            "char_bigram_jaccard", "levenshtein_ratio", "token_jaccard_semantic_proxy",
            "tfidf_cosine", "ensemble_score"
        ] if pairs else []
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if pairs:
            writer.writeheader()
        for p in pairs:
            a, b = p["base_name_a"], p["base_name_b"]
            bg_a, bg_b = char_bigrams(a), char_bigrams(b)
            jac = jaccard(bg_a, bg_b)
            lev = levenshtein_ratio(a, b)
            tok = token_jaccard(a, b)
            vec_a = tfidf_vector(list(bg_a), idf)
            vec_b = tfidf_vector(list(bg_b), idf)
            cos = cosine(vec_a, vec_b)

            ensemble = (
                weights.get("char_bigram", 0.25) * jac +
                weights.get("levenshtein", 0.25) * lev +
                weights.get("token", 0.25) * tok +
                weights.get("tfidf", 0.25) * cos
            )
            p["char_bigram_jaccard"] = round(jac, 4)
            p["levenshtein_ratio"] = round(lev, 4)
            p["token_jaccard_semantic_proxy"] = round(tok, 4)
            p["tfidf_cosine"] = round(cos, 4)
            p["ensemble_score"] = round(ensemble, 4)
            writer.writerow(p)

    print(f"scored_pairs={len(pairs)}", file=sys.stderr)


if __name__ == "__main__":
    main()
