"""A downloaded guideline is stored with its source, licence and hash, searchable, and staged only as draft."""
import pytest

from modules.smartrx import guidelines, ingestion_adapters
from smartrx_pipeline.ingest_document import import_document
from tests.test_smartrx_api import owner_cursor  # noqa: F401  (fixture)

SID = "TEST_DOC_IMPORT"
TEXT = ("<html><body><h1>Zebrafever management</h1><p>Synthetic test document. For zebrafever in adults, offer quillamycin as the first "
        "choice and review after forty eight hours. This paragraph exists only for an automated test.</p></body></html>")
META = {"publisher": "ICMR", "source_id": SID, "title": "Synthetic test guideline", "url": "https://www.icmr.gov.in/guidelines/test",
        "version": "v1", "retrieved": "2026-12-23", "published": "2026-01-02", "licence": "synthetic test licence"}


@pytest.fixture
def document(tmp_path, owner_cursor):
    path = tmp_path / "zebrafever.html"
    path.write_text(TEXT, encoding="utf-8")
    yield path
    owner_cursor.connection.rollback()
    owner_cursor.execute("DELETE FROM smartrx.clinical_evidence_record WHERE document_identifier LIKE %s", (f"{SID}:%",))
    for table in ("guideline_passage", "guideline_document", "guideline_source"):
        owner_cursor.execute(f"DELETE FROM smartrx.{table} WHERE source_id = %s", (SID,))
    owner_cursor.connection.commit()


def test_an_imported_document_keeps_its_provenance_and_stays_a_draft(document, owner_cursor):
    conn = owner_cursor.connection
    done = import_document(conn, document, META)
    assert done["passages_staged"] == 1 and len(done["sha256"]) == 64

    owner_cursor.execute("SELECT publisher, url, version_or_date, downloaded_on, sha256, licence, jurisdiction FROM smartrx.guideline_source WHERE source_id = %s", (SID,))
    assert owner_cursor.fetchone() == ("ICMR", META["url"], "v1 (published 2026-01-02)", "2026-12-23", done["sha256"], META["licence"], "India")
    hits = guidelines.search(owner_cursor, "zebrafever quillamycin")
    assert hits and hits[0]["source_id"] == SID
    owner_cursor.execute("SELECT DISTINCT approval_status, knowledge_layer, source_id FROM smartrx.clinical_evidence_record WHERE document_identifier LIKE %s", (f"{SID}:%",))
    assert owner_cursor.fetchall() == [("draft", "reference", "SRC_ICMR")]

    import_document(conn, document, META)      # the same file again changes nothing
    owner_cursor.execute("SELECT count(*) FROM smartrx.clinical_evidence_record WHERE document_identifier LIKE %s", (f"{SID}:%",))
    assert owner_cursor.fetchone()[0] == 1


@pytest.mark.parametrize("change", [{"licence": ""}, {"url": "https://example.com/icmr.pdf"}, {"url": "http://www.icmr.gov.in/x"},
                                    {"publisher": "BMJ"}, {"retrieved": "last week"}])
def test_a_document_that_cannot_be_cited_is_refused(document, owner_cursor, change):
    with pytest.raises(ValueError):
        import_document(owner_cursor.connection, document, {**META, **change})
    owner_cursor.execute("SELECT count(*) FROM smartrx.guideline_source WHERE source_id = %s", (SID,))
    assert owner_cursor.fetchone()[0] == 0


def test_a_source_sync_takes_only_that_publishers_documents(document, owner_cursor):
    import_document(owner_cursor.connection, document, META)
    owner_cursor.execute("DELETE FROM smartrx.clinical_evidence_record WHERE document_identifier LIKE %s", (f"{SID}:%",))
    ingestion_adapters.sync_source(owner_cursor, "SRC_NICE")
    ingestion_adapters.sync_source(owner_cursor, "SRC_WHO_AWARE")
    owner_cursor.execute("SELECT count(*) FROM smartrx.clinical_evidence_record WHERE document_identifier LIKE %s", (f"{SID}:%",))
    assert owner_cursor.fetchone()[0] == 0
    ingestion_adapters.sync_source(owner_cursor, "SRC_ICMR")
    owner_cursor.execute("SELECT DISTINCT source_id FROM smartrx.clinical_evidence_record WHERE document_identifier LIKE %s", (f"{SID}:%",))
    assert owner_cursor.fetchall() == [("SRC_ICMR",)]
