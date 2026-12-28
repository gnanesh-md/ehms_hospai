import assert from "node:assert/strict"
import { reviewLimitations } from "../src/lib/reviewLimitations"
import type { CaseReview } from "../src/services/smartrx"

const base = {
  status: "ok", deterministic: { ran: true, check_status: "complete", alerts: [] }, conclusion: "", summary: "", condition_reviews: [], medicine_reviews: [],
  positive_observations: [], concerns: [], unverified_observations: [], gaps: [], investigations: [], alternatives: [], symptom_matches: [], questions: [], fact_reviews: [],
} as CaseReview

// nothing missing: no line is invented
assert.deepEqual(reviewLimitations(base), [])

const broken = reviewLimitations({
  ...base,
  deterministic: { ran: true, check_status: "partial", partial_reasons: ["no_weight"], alerts: [] },
  dataset: { available: true, facts_given: 0, facts_cited: 0, resolved: {}, unmatched: ["Zyx"] },
  context: { allergies: { state: "unknown" }, conditions: { state: "known", items: [] } },
  alternatives: [{ instead_of: "a", option: "b", reason: "", evidence: [], safety_checked: false }],
}, ["CBC"])
for (const part of ["incomplete: no_weight", "Zyx", "allergies", "not fully safety-checked", "CBC"]) assert.ok(broken.some((l) => l.includes(part)), part)
assert.ok(!broken.some((l) => l.includes("conditions")))

const noAi = reviewLimitations({ ...base, status: "unavailable", deterministic: { ran: false, alerts: [] } }, ["CBC"])
assert.ok(noAi.some((l) => l.includes("did not run")) && noAi.some((l) => l.includes("no AI assessment")))

// with per-test rows, only the ones without an assessment are listed
const row = (test: string, assessment: "supported" | "not_assessed") => ({ test, assessment, reason: "", evidence: [], basis: [], on_file: [] })
const rows = reviewLimitations({ ...base, investigation_reviews: [row("CBC", "supported"), row("LFT", "not_assessed")] }, ["CBC", "LFT"])
assert.equal(rows.length, 1)
assert.ok(rows[0].includes("LFT") && !rows[0].includes("CBC"))

console.log("review limitations: ok")
