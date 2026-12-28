/**
 * An incomplete safety check says why, by name.
 *   npm run test:smartrx-check-reasons
 */
import assert from "node:assert/strict"
import { deriveSafetyChecks } from "../src/components/doctor/smartrx/assessmentModel"
import type { SmartRxResult } from "../src/services/smartrx"

const item = (input: string, matched: boolean, checked: string[] = []) => ({ index: 0, input, matched, ingredients: [], rule_coverage: { checked, no_rule_for: [] } })
const detail = (result: Partial<SmartRxResult>, id: string) =>
  deriveSafetyChecks({ status: "ok", alerts: [], ...result } as SmartRxResult).find((c) => c.id === id)!.detail

assert.equal(detail({ items: [item("Paracetamol", true)] }, "dosage_validation"), "Approved dose rule unavailable for Paracetamol")
assert.equal(detail({ items: [item("Xyzol", false)] }, "dosage_validation"), "Medicine identity unresolved: Xyzol")
assert.match(detail({ items: [item("Paracetamol", true)], context: { age_years: 4 } }, "dosage_validation"), /^Patient weight required/)
assert.match(detail({ items: [item("Xyzol", false)] }, "drug_interaction"), /incomplete: Xyzol not identified/)
assert.match(detail({ items: [item("Paracetamol", true)] }, "renal_safety"), /kidney function \(eGFR\/creatinine\) not recorded/)
assert.equal(detail({ items: [item("Paracetamol", true)], context: { egfr: 90 } }, "renal_safety"), "Approved renal rule unavailable for Paracetamol")

console.log("smartrx check reasons: all checks passed")
