"""List records that may carry the payer the application once invented ("Star Health", policy SH-POL-2026 or SH-9921045).

    python scripts/find_invented_payer.py --database-url postgresql://OWNER@host/db [--sync-store path/to/sync-kv.json]

Read-only: it opens a read-only transaction and changes nothing. A hit is a record for a billing officer to check against the patient's
own documents; correcting it is their decision and goes through the normal billing screens, so the change is audited. A genuine Star Health
patient is not listed unless one of the invented numbers is on the record. Run it as the owner role: row-level security hides other hospitals.
"""
import argparse
import json
import sys

MARKERS = ("SH-POL-2026", "SH-9921045")


def scan_database(url):
    import psycopg2
    from psycopg2 import sql

    conn = psycopg2.connect(url)
    conn.set_session(readonly=True)
    cur = conn.cursor()
    cur.execute("""SELECT c.table_schema, c.table_name, c.column_name FROM information_schema.columns c
                   JOIN information_schema.tables t USING (table_schema, table_name)
                   WHERE t.table_type = 'BASE TABLE' AND c.table_schema NOT IN ('pg_catalog', 'information_schema')
                     AND c.data_type IN ('text', 'character varying', 'json', 'jsonb') ORDER BY 1, 2, 3""")
    hits = []
    for schema, table, column in cur.fetchall():
        where = sql.SQL(" OR ").join(sql.SQL("{}::text LIKE {}").format(sql.Identifier(column), sql.Literal(f"%{m}%")) for m in MARKERS)
        cur.execute(sql.SQL("SELECT to_jsonb(r) ->> 'id', to_jsonb(r) ->> 'patient_id', to_jsonb(r) ->> 'hospital_id' FROM {}.{} r WHERE {}").format(
            sql.Identifier(schema), sql.Identifier(table), where))
        hits += [{"where": f"{schema}.{table}.{column}", "id": i, "patient_id": p, "hospital_id": h} for i, p, h in cur.fetchall()]
    conn.close()
    return hits


def scan_sync_store(path):
    """The browser-synced collections, which hold records the database never saw."""
    hits = []

    def walk(node, key):
        if isinstance(node, str):
            if node[:1] in "[{":
                try:
                    return walk(json.loads(node), key)
                except ValueError:
                    pass
            return
        if isinstance(node, dict):
            if any(isinstance(v, str) and any(m in v for m in MARKERS) for v in node.values()):
                hits.append({"where": f"sync-store:{key}", "id": node.get("id"), "patient_id": node.get("patientId") or node.get("mrn"), "hospital_id": None})
            for v in node.values():
                walk(v, key)
        elif isinstance(node, list):
            for v in node:
                walk(v, key)

    with open(path, encoding="utf-8") as f:
        for key, value in json.load(f).items():
            walk(value, key)
    return hits


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--database-url", required=True, help="named explicitly, so the report is never run against the wrong database by default")
    ap.add_argument("--sync-store")
    args = ap.parse_args()
    hits = scan_database(args.database_url) + (scan_sync_store(args.sync_store) if args.sync_store else [])
    json.dump({"records_to_check": len(hits), "records": hits}, sys.stdout, indent=1)
    print()


if __name__ == "__main__":
    main()
