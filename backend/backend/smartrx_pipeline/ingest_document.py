"""Import one ICMR, WHO or NICE document that a person downloaded from the publisher, with where it came from and on what terms.

    cd backend/backend
    python smartrx_pipeline/ingest_document.py --file ng28.pdf --publisher NICE --source-id NICE_NG28 \
        --title "Type 2 diabetes in adults: management" --url https://www.nice.org.uk/guidance/ng28 \
        --version NG28 --published 2015-12-02 --retrieved 2026-12-01 --licence "<the licence this hospital holds>"

Nothing is fetched from the internet and nothing about a patient is sent anywhere. The pages are indexed for guideline search and staged as
DRAFT reference evidence: no clinical rule is created or approved. Whether the hospital may use a document this way is a licensing decision
for the hospital (NICE and WHO restrict some reuse); the licence given here is recorded, not checked.
"""
import argparse
import os
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from modules.smartrx import ingestion_adapters  # noqa: E402
from smartrx_pipeline.step4_index_guidelines import extract_html, extract_pdf, sha256_file, store_document  # noqa: E402

# publisher -> (registry source, jurisdiction, the address the document must come from)
PUBLISHERS = {
    "ICMR": ("SRC_ICMR", "India", r"(^|\.)icmr\.(gov|org|res)\.in$"),
    "WHO": ("SRC_WHO_AWARE", "WHO", r"(^|\.)who\.int$"),
    "NICE": ("SRC_NICE", "International", r"(^|\.)nice\.org\.uk$"),
}


def _checked(meta: dict) -> dict:
    meta = {k: str(v or "").strip() for k, v in meta.items()}
    for key in ("publisher", "source_id", "title", "url", "version", "retrieved", "licence"):
        if not meta.get(key):
            raise ValueError(f"{key} is required: a document without it cannot be cited")
    if meta["publisher"] not in PUBLISHERS:
        raise ValueError(f"publisher must be one of {', '.join(PUBLISHERS)}")
    if not re.fullmatch(r"[A-Za-z0-9_\-]{3,40}", meta["source_id"]):
        raise ValueError("source_id must be 3 to 40 letters, digits, _ or -")
    host = re.match(r"https://([^/:?#]+)", meta["url"])
    if not host or not re.search(PUBLISHERS[meta["publisher"]][2], host.group(1).lower()):
        raise ValueError(f"url must be the https address of the document on {meta['publisher']}'s own site")
    for key in ("retrieved", "published"):
        if meta.get(key):
            date.fromisoformat(meta[key])
    return meta


def import_document(conn, path: Path, meta: dict) -> dict:
    """Register, index and stage one document in a single transaction. Returns what was stored."""
    meta, path = _checked(meta), Path(path)
    suffix = path.suffix.lower()
    if suffix not in (".pdf", ".html"):
        raise ValueError("only PDF and HTML documents can be imported")
    registry_id, jurisdiction, _ = PUBLISHERS[meta["publisher"]]
    digest = sha256_file(path)
    pages = extract_pdf(path) if suffix == ".pdf" else extract_html(path)
    readable = [p for p in pages if p[2] in ("text", "html") and len(p[1]) > 80]
    if not readable:
        raise ValueError("no readable text in this document (a scanned copy needs OCR: see step4_index_guidelines.py --ocr)")
    version = meta["version"] + (f" (published {meta['published']})" if meta.get("published") else "")
    sid = meta["source_id"]
    try:
        cur = conn.cursor()
        cur.execute("SELECT publisher FROM smartrx.guideline_source WHERE source_id = %s", (sid,))
        held = cur.fetchone()
        if held and held[0] != meta["publisher"]:
            raise ValueError(f"{sid} already belongs to {held[0]}")
        cur.execute("""INSERT INTO smartrx.guideline_source (source_id, source_name, publisher, url, version_or_date, downloaded_on, filename, sha256, licence, jurisdiction)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (source_id) DO UPDATE SET source_name = EXCLUDED.source_name, url = EXCLUDED.url, version_or_date = EXCLUDED.version_or_date,
                           downloaded_on = EXCLUDED.downloaded_on, filename = EXCLUDED.filename, sha256 = EXCLUDED.sha256, licence = EXCLUDED.licence""",
                    (sid, meta["title"], meta["publisher"], meta["url"], version[:64], meta["retrieved"], path.name, digest, meta["licence"], jurisdiction))
        store_document(cur, sid, digest, None, pages)
        ingestion_adapters.ensure_default_sources(cur)
        for label, text, _method, _conf in readable:
            ingestion_adapters.stage_evidence_record(
                cur, source_id=registry_id, source_version=version, document_identifier=f"{sid}:{meta['title'][:80]}", section_or_page=f"p.{label}",
                supporting_text=" ".join(text.split())[:1200], evidence_type="guideline", jurisdiction=jurisdiction)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"source_id": sid, "sha256": digest, "pages": len(pages), "passages_staged": len(readable), "approval_status": "draft"}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", required=True, type=Path)
    for flag in ("publisher", "source-id", "title", "url", "version", "retrieved", "licence"):
        ap.add_argument(f"--{flag}", required=True)
    ap.add_argument("--published", default="")
    args = vars(ap.parse_args())
    path = args.pop("file")

    import psycopg2
    from utils.database import DATABASE_ADMIN_URL, _normalize_database_url

    conn = psycopg2.connect(_normalize_database_url(DATABASE_ADMIN_URL))
    try:
        print(import_document(conn, path, args))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
