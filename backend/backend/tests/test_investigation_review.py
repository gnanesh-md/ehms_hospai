"""Each ordered test gets one row; "supported" needs a line that names it; a result on file comes from the records, not the model. Contract
tests with controlled model replies: they say nothing about what a live model would answer."""
from modules.smartrx import case_review, investigation_review

FACTS = [
    {"id": "passage:S:1", "kind": "guideline_passage", "medicine": None, "text": "Serum creatinine should be checked before the drug is started.", "status": "reference_passage", "severity": None, "source": "g"},
    {"id": "passage:S:2", "kind": "guideline_passage", "medicine": None, "text": "Rest and fluids are advised.", "status": "reference_passage", "severity": None, "source": "g"},
]
ENGINE = {"ran": True, "check_status": "complete", "alerts": []}


def run(rows, ordered, applies=("passage:S:1", "passage:S:2"), snapshot=None):
    model = {"investigation_reviews": rows, "fact_reviews": [{"id": i, "applies": True, "why": "w"} for i in applies]}
    return case_review.assemble(model, facts=FACTS, deterministic=ENGINE, prescribed=["Metformin"], ordered=ordered, snapshot=snapshot)


def by_test(report):
    return {r["test"]: r for r in report["investigation_reviews"]}


def test_every_ordered_test_has_one_row_and_invented_ones_are_dropped():
    report = run([{"test": "MRI brain", "assessment": "supported", "evidence": ["passage:S:1"]}], ["Serum creatinine", "CBC"])
    assert [r["test"] for r in report["investigation_reviews"]] == ["Serum creatinine", "CBC"]
    assert {r["assessment"] for r in report["investigation_reviews"]} == {"not_assessed"}


def test_supported_needs_a_line_that_names_the_test():
    rows = [{"test": "Serum creatinine", "assessment": "supported", "reason": "r", "evidence": ["passage:S:1"]},
            {"test": "Complete Blood Count (CBC)", "assessment": "supported", "reason": "r", "evidence": ["passage:S:2"]},
            {"test": "Chest X-Ray PA View", "assessment": "requires_review", "reason": "not needed", "evidence": []}]
    got = by_test(run(rows, [r["test"] for r in rows]))
    assert got["Serum creatinine"]["assessment"] == "supported" and got["Serum creatinine"]["evidence"] == ["passage:S:1"]
    assert got["Complete Blood Count (CBC)"]["assessment"] == "insufficient_evidence" and got["Complete Blood Count (CBC)"]["evidence"] == []
    assert got["Chest X-Ray PA View"]["assessment"] == "requires_review" and "own view" in got["Chest X-Ray PA View"]["basis"][0]


def test_a_line_the_model_said_does_not_apply_is_no_support():
    report = run([{"test": "Serum creatinine", "assessment": "supported", "evidence": ["passage:S:1"]}], ["Serum creatinine"], applies=())
    assert report["investigation_reviews"][0]["assessment"] == "insufficient_evidence"


def test_the_claim_check_can_withdraw_support():
    report = run([{"test": "Serum creatinine", "assessment": "supported", "reason": "r", "evidence": ["passage:S:1"]}], ["Serum creatinine"])
    by_id = {f["id"]: f for f in FACTS}
    assert [c[0] for c in case_review.claims_of(report, by_id)] == ["investigation"]
    case_review.apply_claim_checks(report, by_id, {("investigation", 0): {"supported": False, "quote": ""}})
    assert report["investigation_reviews"][0]["assessment"] == "insufficient_evidence" and report["investigation_reviews"][0]["evidence"] == []


def test_a_result_on_file_is_read_from_the_records_with_or_without_the_model():
    snapshot = {"labs": {"items": [{"value": "Serum creatinine 1.4 mg/dL", "timestamp": "2026-12-01T09:00:00", "source_table": "lab_results"}]}}
    for rows in (investigation_review.unassessed(["Serum creatinine", "CBC"], snapshot), run([], ["Serum creatinine", "CBC"], snapshot=snapshot)["investigation_reviews"]):
        assert [len(r["on_file"]) for r in rows] == [1, 0]
        assert rows[0]["on_file"][0]["date"] == "2026-12-01"
