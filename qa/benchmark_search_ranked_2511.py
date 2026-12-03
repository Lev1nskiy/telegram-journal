"""Real archive, E5 and production search on a separate, frozen ranked set."""
import argparse
import hashlib
import json
import math
import time
from pathlib import Path
from statistics import mean

from qa.benchmark_relevance_2511 import TOPICS, JUNK, metrics
from qa.benchmark_search_250 import model
from qa.search_fixture_250 import drain, message, profile
from search_contracts import parse_query
from search_providers import HybridSearchProvider


CORPUS = Path(__file__).resolve().parent / "corpus2511/search-ranked-20261203.json"
CORPUS_SHA256 = "a4fafe001895d0276552e18d28ef3febbf9ec1d8ea31bca9eb1c5afb04fd348b"


def validate(cases):
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Duplicate search case")
    for case in cases:
        ids = [row["id"] for row in case["messages"]]
        gold = case["gold"]
        if ids != list(range(1, len(ids) + 1)):
            raise ValueError("Messages must have consecutive identities")
        if len(gold) not in (0, 5) or len(set(gold)) != len(gold) or not set(gold) <= set(ids):
            raise ValueError("Expected zero or five unique relevant results")
        if any(row.get("reply", 0) >= row["id"] for row in case["messages"]):
            raise ValueError("Replies must refer to a preceding message")
    if not any(case["gold"] for case in cases) or all(case["gold"] for case in cases):
        raise ValueError("Positive and no-answer cases are required")


def score_ranked(observations):
    answerable = [row for row in observations if row["gold"]]
    empty = [row for row in observations if not row["gold"]]
    pairs = [
        dict(gold=doc in row["gold"], accepted=doc in row["hits"])
        for row in observations for doc in row["documents"]
    ]
    precisions, recalls, ndcgs, reciprocal_ranks = [], [], [], []
    for row in answerable:
        hits, gold = row["hits"], set(row["gold"])
        gains = [doc in gold for doc in hits[:5]]
        precisions.append(sum(gains) / 5)
        recalls.append(sum(gains) / len(gold))
        ideal = sum(1 / math.log2(rank + 2) for rank in range(min(5, len(gold))))
        ndcgs.append(sum(gain / math.log2(rank + 2) for rank, gain in enumerate(gains)) / ideal)
        reciprocal_ranks.append(next((1 / rank for rank, doc in enumerate(hits, 1) if doc in gold), 0))
    return dict(**metrics(pairs), precision_at_5=mean(precisions), recall_at_5=mean(recalls),
                ndcg_at_5=mean(ndcgs), mrr=mean(reciprocal_ranks),
                correct_empty=mean(not row["hits"] for row in empty),
                answerable_queries=len(answerable), no_answer_queries=len(empty))


def retrieve(index, query, now, mode):
    result = HybridSearchProvider(index).search(parse_query(11, query, now=now, mode=mode))
    return [item.source_id for item in result]


def ranked_experiment(cases, encoder):
    observations = {name: [] for name in ("exact", "e5", "baseline_hybrid", "topic_hybrid")}
    for case in cases:
        store, index = profile(encoder=encoder)
        now = int(time.time())
        try:
            for row in case["messages"]:
                reply = {"reply_to_message": {"message_id": row["reply"]}} if "reply" in row else {}
                message(store, row["id"], row["text"], now=now - len(case["messages"]) + row["id"], **reply)
            drain(index)
            spec = encoder.spec
            try:
                encoder.spec = dict(spec, topic_ranking=False)
                for name, mode in (("exact", "exact"), ("e5", "semantic"), ("baseline_hybrid", "hybrid")):
                    hits = retrieve(index, case["query"], now, mode)
                    observations[name].append(dict(id=case["id"], hits=hits, gold=case["gold"],
                                                  documents=[row["id"] for row in case["messages"]]))
            finally:
                encoder.spec = spec
            hits = retrieve(index, case["query"], now, "hybrid")
            observations["topic_hybrid"].append({**observations["baseline_hybrid"][-1], "hits": hits})
        finally:
            store.db.close()
    return {name: score_ranked(rows) for name, rows in observations.items()}, observations


def legacy_pairs(encoder):
    """Same 12 by 84 corpus and split. Historical cross-encoder stays intact."""
    texts = [text for _, group in TOPICS for text in group.split("|")] + JUNK
    store, index = profile(encoder=encoder)
    now = int(time.time())
    try:
        for i, text in enumerate(texts, 1):
            message(store, i, text, now=now)
        drain(index)
        observations = []
        for i, (query, _) in enumerate(TOPICS):
            hits = set(retrieve(index, query, now, "hybrid"))
            for j in range(len(texts)):
                observations.append(dict(query_id=i, document_id=j, gold=j // 6 == i and j < 72,
                                         accepted=j + 1 in hits))
        return {name: metrics([r for r in observations if (r["query_id"] < 6) == (name == "validation")])
                for name in ("validation", "test")}, observations
    finally:
        store.db.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = CORPUS.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CORPUS_SHA256:
        raise ValueError("Frozen ranked corpus changed")
    cases = json.loads(raw)
    validate(cases)
    start = time.monotonic()
    encoder = model(args.work / "e5")
    ranked, observations = ranked_experiment(cases, encoder)
    paired, paired_rows = legacy_pairs(encoder)
    old = ranked["baseline_hybrid"]
    new = ranked["topic_hybrid"]
    pair = paired["test"]

    def pair_pass(metric):
        return metric["precision"] >= .95 and metric["recall"] >= .85 and metric["hard_negative_false_positive"] <= .05

    ranked_ok = (new["precision_at_5"] >= .90 and new["recall_at_5"] >= .85
                 and new["ndcg_at_5"] > old["ndcg_at_5"] and new["mrr"] > old["mrr"]
                 and new["correct_empty"] >= .95)
    report = dict(format=1, evaluation="hybrid_runtime_v1", corpus_sha256=CORPUS_SHA256,
                  legacy_corpus_sha256=hashlib.sha256(json.dumps([TOPICS, JUNK], ensure_ascii=False).encode()).hexdigest(),
                  quality_gate="PASS" if pair_pass(pair) and pair_pass(new) and ranked_ok else "NO_GO",
                  pair_results=paired, ranked_results=ranked, ranked_observations=observations,
                  legacy_observations=paired_rows, duration_seconds=time.monotonic()-start,
                  annotation="Author-labeled synthetic dialogs. No external human validation.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode())
    print(json.dumps(dict(quality_gate=report["quality_gate"], pair=paired, ranked=ranked), indent=2))


if __name__ == "__main__":
    main()
