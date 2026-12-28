"""One assessment per investigation the doctor ordered.

The model proposes; the same bar as for medicines applies. "Supported" needs a cited dataset line that the model judged to apply and that
names the test. An opinion without one is shown as the AI's own view. Whether a result with that name is already on file is read from the
patient's records, so it is there with or without the model.
"""
import re

from . import case_review_schema as schema

MAX_TESTS = 30
_FILLER = {"test", "tests", "level", "levels", "serum", "plasma", "view", "views", "pa", "ap", "of", "the", "and", "for", "profile"}


def _words(text) -> set:
    return {w for w in re.findall(r"[a-z0-9]{2,}", str(text or "").lower())}


def _names(test) -> list:
    """The ways a test may be written: its words, or the abbreviation given in brackets."""
    text = str(test or "")
    ways = [_words(re.sub(r"\(.*?\)", " ", text)) - _FILLER, *(_words(x) - _FILLER for x in re.findall(r"\((.*?)\)", text))]
    return [w for w in ways if w]


def mentions(text, test) -> bool:
    words = _words(text)
    return any(way <= words for way in _names(test))


def ordered_tests(body) -> list:
    out, seen = [], set()
    for value in body.get("investigations") or []:
        name = " ".join(str(value or "").split())[:120]
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out[:MAX_TESTS]


def on_file(snapshot, test) -> list:
    found = []
    for domain in ("labs", "radiology"):
        for item in ((snapshot or {}).get(domain) or {}).get("items") or []:
            if mentions(item.get("value"), test):
                found.append({"value": str(item.get("value"))[:160], "date": (item.get("timestamp") or "")[:10] or None, "source": item.get("source_table")})
    return found[:3]


def unassessed(tests, snapshot) -> list:
    """The rows when there is no model answer: what is on file, and nothing said about the test itself."""
    return [{"test": t, "assessment": "not_assessed", "reason": "", "evidence": [], "basis": [], "on_file": on_file(snapshot, t)} for t in tests]


def assess(raw_rows, tests, *, facts_by_id, support, snapshot) -> list:
    """`support(ids)` returns the cited ids that exist and that the model judged to apply."""
    rows = schema.items(schema.InvestigationReviewOut, raw_rows, MAX_TESTS * 2)
    out = []
    for row in unassessed(tests, snapshot):
        test = row["test"]
        said = next((r for r in rows if r.test.lower() == test.lower()), None) or next((r for r in rows if _names(r.test) and _names(r.test)[0] in _names(test)), None)
        if said:
            ids = [i for i in support(said.evidence) if mentions(f"{facts_by_id[i].get('text')} {facts_by_id[i].get('medicine')}", test)]
            basis = []
            if said.assessment == "supported" and ids:
                assessment = "supported"
                basis.append("A reference line that names this test supports it." if any(facts_by_id[i]["status"] != "approved" for i in ids)
                             else "An approved entry that names this test supports it.")
            elif said.assessment == "requires_review":
                assessment = "requires_review"
                basis.append("A reference line that names this test is cited." if ids else "This is the AI's own view; no reference line was cited.")
            else:
                assessment = "insufficient_evidence"
                basis.append("No reference line about this test supports an assessment either way.")
            row.update({"assessment": assessment, "reason": said.reason, "evidence": ids, "basis": basis})
        out.append(row)
    return out
