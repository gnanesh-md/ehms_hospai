"""The case review's passage search: meaning-based hits join keyword hits, under the same rule about what is safe to quote."""
import uuid

import pytest

from modules.smartrx import retrieval
from tests.test_smartrx_api import owner_cursor  # noqa: F401  (fixture)
from utils import embeddings

MODEL = "test-embed"
VECTOR = [1.0] + [0.0] * 767


@pytest.fixture
def pages(owner_cursor):
    """Three pages that share no word with the query: a quotable one, a scanned one and one indexed with another model."""
    tag = uuid.uuid4().hex[:8]
    sid = f"HYB-{tag}"
    owner_cursor.execute("INSERT INTO smartrx.guideline_source (source_id, source_name, jurisdiction) VALUES (%s, 'Hybrid test guideline', 'India')", (sid,))
    owner_cursor.execute("INSERT INTO smartrx.guideline_document (source_id, file_sha256, hash_matches_log, pages, extractor_version) VALUES (%s, 'x', TRUE, 3, 't')", (sid,))
    lit = "[" + ",".join(str(x) for x in VECTOR) + "]"
    for page, method, model in (("1", "text", MODEL), ("2", "ocr", MODEL), ("3", "text", "another-model")):
        owner_cursor.execute(
            """INSERT INTO smartrx.guideline_passage (source_id, page, method, text, char_count, text_sha256, embedding, embedding_model)
               VALUES (%s, %s, %s, %s, 40, 'x', %s::vector, %s)""",
            (sid, page, method, "Glucose lowering therapy in advanced nephropathy.", lit, model))
    yield sid
    for table in ("guideline_passage", "guideline_document", "guideline_source"):
        owner_cursor.execute(f"DELETE FROM smartrx.{table} WHERE source_id = %s", (sid,))


def found(sid):
    from utils.database import get_connection, tenant_scope

    with tenant_scope(1), get_connection() as conn:
        got = retrieval.retrieve_passages(conn.cursor(), diagnosis="zzqx unmatched wording")
    return got, [i["source_page"] for i in got["items"] if i["source_id"] == sid]


def test_a_page_with_none_of_the_words_is_found_by_meaning_only_if_it_may_be_quoted(pages, monkeypatch):
    monkeypatch.setenv("VLLM_EMBEDDING_MODEL", MODEL)
    monkeypatch.setattr(embeddings, "generate_embeddings_batch", lambda texts, **_: [VECTOR] * len(texts))
    got, mine = found(pages)
    assert mine == ["1"]        # not the scanned page, not the one indexed with a different model
    assert got["method"] == "hybrid_rrf" and got["vector_search_available"] is True


def test_without_an_embedding_service_it_is_keyword_search(pages, monkeypatch):
    def down(texts, **_):
        raise ConnectionError("no embedding service")

    monkeypatch.setattr(embeddings, "generate_embeddings_batch", down)
    got, mine = found(pages)
    assert mine == [] and got["method"] == "postgres_fts" and got["vector_search_available"] is False


def test_the_excerpt_is_the_part_of_the_page_that_matches():
    text = "preface " * 200 + "metformin must be stopped in severe renal impairment " + "appendix " * 200
    assert "metformin must be stopped" in retrieval._excerpt(text, "metformin renal impairment")


def test_dose_and_danger_searches_get_a_share_and_the_context_search_keeps_its_own(monkeypatch):
    from modules.smartrx import guidelines

    asked = []

    def search(_cur, query, limit=10, **_):
        asked.append(query)
        n = len(asked)
        return [{"source_id": f"S{n}", "source_name": "n", "page": str(i), "verifiable": True, "snippet": "text", "match": "all_terms"} for i in range(4)]

    class Cursor:
        def execute(self, *_a):
            pass

        def fetchone(self):
            return ("2026",)

    monkeypatch.setattr(guidelines, "search", search)
    monkeypatch.setattr(retrieval, "_query_vectors", lambda texts: [None] * len(texts))
    got = retrieval.retrieve_passages(Cursor(), diagnosis="fever", medicines=["Amol", "Bmol"])
    assert asked == ["fever", "fever danger signs urgent referral", "Amol fever", "Bmol fever", "Amol dose mg daily", "Bmol dose mg daily"]
    sources = [i["source_id"] for i in got["items"]]
    assert len(sources) == 10 and sources[:3] == ["S1"] * 3 and set(sources) == {f"S{n}" for n in range(1, 7)}
    assert {i["medicine"] for i in got["items"]} == {None, "Amol", "Bmol"}
