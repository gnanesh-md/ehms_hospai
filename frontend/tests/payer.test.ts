/** A missing payer stays unknown: never self-pay, never an insurer. */
import assert from "node:assert/strict"

import { hasSponsor, payerClass, PAYER_NOT_RECORDED } from "../src/lib/payer"
import { BillingDatabase, type ClaimRecord } from "../src/services/billingDb"

assert.equal(payerClass(undefined), "UNKNOWN")
assert.equal(payerClass(""), "UNKNOWN")
assert.equal(payerClass(PAYER_NOT_RECORDED), "UNKNOWN")
assert.equal(payerClass("Self-Pay"), "SELF_PAY")
assert.equal(payerClass("self pay"), "SELF_PAY")
assert.equal(payerClass("Test Insurer Ltd"), "INSURANCE")
assert.equal(payerClass("PM-JAY (Ayushman Bharat)"), "GOVERNMENT_SCHEME")
assert.equal(payerClass("CGHS"), "GOVERNMENT_SCHEME")
assert.equal(payerClass("Acme Works", "Corporate"), "CORPORATE")
assert.equal(payerClass("Nesic General"), "INSURANCE") // "esi" inside a name is not the scheme
for (const nobody of [undefined, "", PAYER_NOT_RECORDED, "Self-Pay"]) assert.equal(hasSponsor(nobody), false)
for (const sponsor of ["Test Insurer Ltd", "CGHS"]) assert.equal(hasSponsor(sponsor), true)
console.log("PASS payer classification")

const items = [{ id: "i1", description: "Bed", category: "Room / Bed Charges", cptCode: "", quantity: 1, unitPrice: 1000, total: 1000, insuranceCovered: 800, patientPayable: 200 }]
const bill = (umr: string, extra: Partial<ClaimRecord>) =>
  BillingDatabase.createClaim({ patientId: umr, mrn: umr, patientName: umr, department: "Inpatient", carePathway: "Inpatient", items, subtotal: 1000, totalAmount: 1000, ...extra })

const unknown = bill("UMR-PAY-1", {})
assert.equal(unknown.insuranceProvider, PAYER_NOT_RECORDED)
assert.equal(unknown.policyNumber, "")
assert.equal(unknown.insurancePortion, 0)
assert.equal(unknown.patientPortion, 1000)

const self = bill("UMR-PAY-2", { insuranceProvider: "Self-Pay" })
assert.equal(self.insuranceProvider, "Self-Pay")
assert.equal(self.patientPortion, 1000)

const insured = bill("UMR-PAY-3", { insuranceProvider: "Test Insurer Ltd" })
assert.equal(insured.insuranceProvider, "Test Insurer Ltd")
assert.equal(insured.insurancePortion, 800)
assert.equal(insured.policyNumber, "POL-UNSPECIFIED")
console.log("PASS bills keep the recorded payer and invent none")
process.exit(0)
