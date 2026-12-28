"""Guideline retrieval quality against stored relevance judgments.

    cd backend/backend
    DATABASE_URL=<a database with the guideline library indexed> python smartrx_pipeline/retrieval_benchmark.py --out results.json

Read only. The judgments (retrieval_judgments.json) are engineering-level and not clinician reviewed, so the figures say how well search
finds the pages a developer marked, not that the retrieval is clinically adequate.
"""
import argparse
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import psycopg2  # noqa: E402

from modules.smartrx import guidelines, hybrid_rag, retrieval  # noqa: E402

JUDGMENTS = Path(__file__).with_name("retrieval_judgments.json")
K = 8


def relevant_pages(cur, query) -> set:
    cur.execute("SELECT source_id, page, text FROM smartrx.guideline_passage WHERE source_id = ANY(%s)", (query["sources"],))
    patterns = [re.compile(p, re.I) for p in query["all_of"]]
    return {(s, str(p)) for s, p, text in cur.fetchall() if all(x.search(text) for x in patterns)}


def fts(cur, q):
    return [{**h, "evidence_id": f"passage:{h['source_id']}:{h['page']}"} for h in guidelines.search(cur, q["query"], limit=K)]


def vector(cur, q):
    vec = hybrid_rag._cached_query_embedding(q["query"])
    if not vec:
        return None
    lit = "[" + ",".join(f"{float(x):.6f}" for x in vec) + "]"
    cur.execute("SELECT source_id, page FROM smartrx.guideline_passage WHERE embedding IS NOT NULL ORDER BY embedding <=> %s::vector LIMIT %s", (lit, K))
    return [{"source_id": s, "page": p, "evidence_id": f"passage:{s}:{p}"} for s, p in cur.fetchall()]


def hybrid(cur, q):
    vec = vector(cur, q)
    return None if vec is None else hybrid_rag._rrf_merge(fts(cur, q), vec, limit=K)


def runtime(cur, q):
    """What the case review actually gives the model: one search for the diagnosis and one per medicine."""
    got = retrieval.retrieve_passages(cur, diagnosis=q["diagnosis"], medicines=q["medicines"], limit=10)
    return [{"source_id": i["source_id"], "page": i["source_page"]} for i in got["items"]]


METHODS = {"full_text": fts, "vector": vector, "hybrid_rrf": hybrid, "case_review_runtime": runtime}


def score(rows):
    return {"queries": len(rows), "hit_rate": round(sum(r["hit"] for r in rows) / len(rows), 3),
            "precision": round(statistics.mean(r["precision"] for r in rows), 3), "recall": round(statistics.mean(r["recall"] for r in rows), 3),
            "median_ms": round(statistics.median(r["ms"] for r in rows), 1), "p95_ms": round(sorted(r["ms"] for r in rows)[int(0.95 * (len(rows) - 1))], 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--judgments", type=Path, default=JUDGMENTS)
    args = ap.parse_args()
    url = os.environ["DATABASE_URL"]      # named explicitly: never fall back to the application's database
    conn = psycopg2.connect(url)
    conn.set_session(readonly=True, autocommit=True)
    cur = conn.cursor()
    cur.execute("SELECT count(*), count(embedding), count(DISTINCT embedding_model), min(embedding_model), min(vector_dims(embedding)), max(vector_dims(embedding)) FROM smartrx.guideline_passage")
    passages, embedded, models, model, dmin, dmax = cur.fetchone()
    out = {"corpus": {"passages": passages, "embedded": embedded, "embedding_models": models, "embedding_model": model, "dimensions": [dmin, dmax]},
           "k": K, "methods": {}, "queries": []}
    questions = json.loads(args.judgments.read_text(encoding="utf-8"))["queries"]
    truth = {q["id"]: relevant_pages(cur, q) for q in questions}
    unjudged = [i for i, pages in truth.items() if not pages]
    results = {name: [] for name in METHODS}
    for q in questions:
        entry = {"id": q["id"], "query": q["query"], "expected": sorted(f"{s} p{p}" for s, p in truth[q["id"]]), "retrieved": {}}
        for name, fn in METHODS.items():
            started = time.perf_counter()
            hits = fn(cur, q) if truth[q["id"]] else None
            ms = (time.perf_counter() - started) * 1000
            if hits is None:
                continue
            got = [(h["source_id"], str(h["page"])) for h in hits]
            found = set(got) & truth[q["id"]]
            entry["retrieved"][name] = [f"{s} p{p}" + (" *" if (s, p) in found else "") for s, p in got]
            results[name].append({"category": q["category"], "critical": q["critical"], "hit": bool(found), "ms": ms,
                                  "precision": len(found) / len(got) if got else 0.0, "recall": len(found) / min(len(truth[q["id"]]), K)})
        out["queries"].append(entry)
    for name, rows in results.items():
        if not rows:
            out["methods"][name] = "not run: no embeddings or no query embedding service"
            continue
        critical = [r for r in rows if r["critical"]]
        out["methods"][name] = {**score(rows), "critical_hit_rate": score(critical)["hit_rate"] if critical else None,
                                "by_category": {c: score([r for r in rows if r["category"] == c])["hit_rate"] for c in sorted({r["category"] for r in rows})}}
    out["queries_without_a_relevant_page"] = unjudged
    args.out.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({"corpus": out["corpus"], "methods": out["methods"], "queries_without_a_relevant_page": unjudged}, indent=1))


if __name__ == "__main__":
    main()
