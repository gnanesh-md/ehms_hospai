"""Stage 4: guideline passages for a case: PostgreSQL full-text search, joined with pgvector similarity where an embedding service is configured.

Exact structured rule matching stays the authority for safety alerts; these passages only support what the review says.
"""
from __future__ import annotations

import logging
import re
from itertools import zip_longest
from typing import Any

logger = logging.getLogger(__name__)
EMBED_TIMEOUT_S = 5     # a review must not hang because the embedding service is down
EXCERPT = 600
CONTEXT_SHARE = 3


def build_context_query(
    *,
    diagnosis: str = "",
    conditions: list[str] | None = None,
    symptoms: list[str] | None = None,
    medicines: list[str] | None = None,
    patient: dict[str, Any] | None = None,
) -> str:
    patient = patient or {}
    parts: list[str] = []
    if diagnosis.strip():
        parts.append(diagnosis.strip())
    parts.extend(c.strip() for c in (conditions or []) if c and c.strip())
    parts.extend(s.strip() for s in (symptoms or []) if s and s.strip())
    parts.extend(m.strip() for m in (medicines or []) if m and m.strip())
    if patient.get("pregnant"):
        parts.append("pregnancy")
    if patient.get("lactating"):
        parts.append("breastfeeding lactation")
    if patient.get("creatinine_mg_dl") is not None or patient.get("egfr") is not None:
        parts.append("renal kidney")
    if patient.get("liver_disease") and patient.get("liver_disease") != "none":
        parts.append("hepatic liver")
    if patient.get("age") is not None:
        try:
            age = float(patient["age"])
            if age < 18:
                parts.append("paediatric child")
            elif age >= 65:
                parts.append("elderly older")
        except (TypeError, ValueError):
            pass
    return " ".join(parts).strip()


_CITATION = re.compile(r"\b\d{4};\s?\d+[:(]|\bet al\b|\bdoi\b|\bJ Am\b|\bLancet\b|\bBMJ\b", re.I)


def _looks_like_references(text: str) -> bool:
    """A bibliography page matches every clinical word and says nothing: not usable as support for a statement."""
    return len(_CITATION.findall(text)) >= 2


def _query_vectors(texts: list[str]) -> list[str | None]:
    """The queries as pgvector literals, in one bounded call. None wherever no embedding is to be had."""
    from utils.embeddings import generate_embeddings_batch

    try:
        vectors = generate_embeddings_batch(texts, timeout=EMBED_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001
        logger.warning("SmartRx retrieval: embeddings unavailable (%s)", exc)
        return [None] * len(texts)
    return ["[" + ",".join(f"{float(x):.6f}" for x in v) + "]" if v and len(v) == 768 else None for v in vectors]


def _excerpt(text: str, query: str) -> str:
    """The stretch of the page that holds most of the query's words, not just its first lines."""
    text = " ".join((text or "").split())
    words = [w for w in set(re.findall(r"[a-z]{4,}", query.lower()))]
    starts = range(0, max(1, len(text) - EXCERPT + 1), EXCERPT // 4)
    best = max(starts, key=lambda i: sum(w in text[i:i + EXCERPT].lower() for w in words))
    return text[best:best + EXCERPT]


def _similar_pages(cur, vector: str, query: str, limit: int) -> list[dict[str, Any]]:
    """Pages close in meaning, held to the same rule as keyword hits: only text reliable enough to quote, from a file that matches its log."""
    from . import quotes, vocabulary
    from utils.embeddings import _cfg

    guarded = not cur.connection.autocommit      # a savepoint keeps a failure here from undoing the caller's transaction
    if guarded:
        cur.execute("SAVEPOINT similar_pages")
    try:
        cur.execute(
            f"""SELECT p.source_id, s.source_name, p.page, p.text
                FROM smartrx.guideline_passage p
                JOIN smartrx.guideline_source s ON s.source_id = p.source_id
                JOIN smartrx.guideline_document d ON d.source_id = p.source_id
                WHERE p.embedding IS NOT NULL AND p.embedding_model = %(model)s AND p.method = ANY(%(methods)s)
                  AND d.hash_matches_log IS NOT FALSE AND s.source_name !~* '{vocabulary.non_allopathic_pattern()}'
                ORDER BY p.embedding <=> %(v)s::vector LIMIT %(n)s""",
            {"model": _cfg()[1], "methods": list(quotes.VERIFIABLE_METHODS), "v": vector, "n": limit},
        )
        rows = cur.fetchall()
        if guarded:
            cur.execute("RELEASE SAVEPOINT similar_pages")
    except Exception as exc:  # noqa: BLE001  (no pgvector on this server: keyword search still stands)
        if guarded:
            cur.execute("ROLLBACK TO SAVEPOINT similar_pages")
        logger.warning("SmartRx retrieval: vector search unavailable (%s)", type(exc).__name__)
        return []
    return [{"source_id": sid, "source_name": name, "page": page, "verifiable": True, "snippet": _excerpt(text, query), "match": "meaning"}
            for sid, name, page, text in rows]


def _merge(keyword: list[dict[str, Any]], similar: list[dict[str, Any]], limit: int, k: int = 60) -> list[dict[str, Any]]:
    """Reciprocal rank fusion. A page both searches found keeps the keyword snippet, which shows where the words are."""
    score: dict[tuple[str, str], float] = {}
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for found in (keyword, similar):
        for rank, row in enumerate(found, start=1):
            key = (row["source_id"], str(row["page"]))
            score[key] = score.get(key, 0.0) + 1.0 / (k + rank)
            rows.setdefault(key, row)
    return [rows[key] for key in sorted(rows, key=lambda key: -score[key])][:limit]


def retrieve_passages(
    cur,
    *,
    diagnosis: str = "",
    medicines: list[str] | None = None,
    conditions: list[str] | None = None,
    patient: dict[str, Any] | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Guideline passages for this case, from the indexed guideline library (smartrx.guideline_passage, searched by `guidelines.search`).

    Searches for the diagnosis with the patient's circumstances, for its danger signs, for each medicine with the diagnosis and for each
    medicine's dose. The first keeps a share of the result and the searches take turns for the rest, so none can crowd out the others. Only passages whose
    text is reliable enough to quote (`verifiable`) are used. Each carries the source name and version so a citation can say what it
    rests on. Without an embedding service or pgvector this is keyword search alone."""
    from . import guidelines

    queries: list[tuple[str, str | None]] = []
    context_query = build_context_query(diagnosis=diagnosis, conditions=conditions, patient=patient)
    if context_query:
        queries.append((context_query, None))
    if diagnosis.strip():
        queries.append((f"{diagnosis.strip()} danger signs urgent referral", None))
    names = [" ".join(str(m).split())[:60] for m in (medicines or [])[:8]]
    names = [n for n in names if n]
    queries += [(f"{base} {diagnosis}".strip(), base) for base in names]
    queries += [(f"{base} dose mg daily", base) for base in names]
    items: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    versions: dict[str, str] = {}
    meaning_used = False
    found: list[list[tuple[dict[str, Any], str | None]]] = []      # each search's own ranking
    for (query, medicine), vector in zip(queries, _query_vectors([q for q, _ in queries]) if queries else []):
        try:
            rows = guidelines.search(cur, query, limit=8)
        except Exception:
            try:
                cur.connection.rollback()
            except Exception:
                pass
            continue
        rows = [r for r in rows if r.get("verifiable") and r.get("snippet") and not _looks_like_references(r["snippet"])]
        similar = [r for r in _similar_pages(cur, vector, query, 8) if not _looks_like_references(r["snippet"])] if vector else []
        meaning_used = meaning_used or bool(similar)
        found.append([(row, medicine) for row in _merge(rows, similar, 4)])
    # the search on the patient's circumstances keeps its three best pages; then every search takes turns until the result is full
    first = found[0][:CONTEXT_SHARE] if found and context_query else []
    rest = [found[0][len(first):], *found[1:]] if found else []
    for row, medicine in [*first, *(hit for turn in zip_longest(*rest) for hit in turn if hit)]:
        if len(items) >= limit:
            break
        key = (row["source_id"], str(row["page"]))
        if key in seen:
            continue
        seen.add(key)
        if row["source_id"] not in versions:
            try:
                cur.execute("SELECT COALESCE(NULLIF(version_or_date, ''), 'unversioned') FROM smartrx.guideline_source WHERE source_id = %s", (row["source_id"],))
                got = cur.fetchone()
                versions[row["source_id"]] = got[0] if got else "unversioned"
            except Exception:
                versions[row["source_id"]] = "unversioned"
        items.append({
            "evidence_id": f"passage:{row['source_id']}:{row['page']}",
            "source_id": row["source_id"],
            "source_name": row["source_name"],
            "source_version": versions[row["source_id"]],
            "source_page": row["page"],
            "passage_text": row["snippet"].replace("[[", "").replace("]]", "")[:600],
            "medicine": medicine,
            "match": row.get("match", "all_terms"),
            "status": "reference_passage",
        })
    return {"vector_search_available": meaning_used, "method": "hybrid_rrf" if meaning_used else "postgres_fts", "items": items}
