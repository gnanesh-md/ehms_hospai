/**
 * One laboratory test and one scan, from the doctor's order to a verified result, through the services the screens use.
 * Not a browser test and no server: it checks the rules of the workflow (payment before processing, no completion without a result),
 * not the screens.
 *   npm run test:diagnostic-lifecycle
 */
import "./shim"
import assert from "node:assert/strict"
import { BillingDatabase } from "../src/services/billingDb"
import { LabOrderDatabase, invalidateLabOrdersCache } from "../src/services/labOrdersDb"
import { RadiologyWorkflowDb } from "../src/services/radiologyWorkflowDb"
import { placeInvestigations } from "../src/services/ipOrders"

function main() {
const UMR = "PAT-LIFE-1"
const stay = { admissionId: 77, patientId: UMR, patientName: "Synthetic Lifecycle", bedNo: "B7", ward: "3N", attendingDoctorName: "Dr. Test", reason: "fever" } as any

const { labOrder, studies } = placeInvestigations(
  stay,
  undefined,
  [{ name: "Complete Blood Count (CBC)", kind: "Laboratory", group: "Haematology", price: 350 }, { name: "Chest X-Ray PA View", kind: "Radiology", group: "X-Ray", price: 500 }],
  "Routine",
  "",
)
assert.ok(labOrder && studies.length === 1)
const orderId = labOrder.id
// another patient whose name and record number both contain this one's, with the same test waiting to be paid
const other = placeInvestigations(
  { ...stay, admissionId: 78, patientId: `${UMR}2`, patientName: "Synthetic Lifecycle Two", bedNo: "B8" },
  undefined,
  [{ name: "Complete Blood Count (CBC)", kind: "Laboratory", group: "Haematology", price: 350 }, { name: "Chest X-Ray PA View", kind: "Radiology", group: "X-Ray", price: 500 }],
  "Routine",
  "",
)
const studyId = studies[0].id
const order = () => LabOrderDatabase.getOrder(orderId)!
const study = () => RadiologyWorkflowDb.getStudyById(studyId)!

// the billing desk has both charges, at the catalogue's prices
const bill = BillingDatabase.getClaims().find((c) => c.patientId === UMR)!
assert.ok(bill, "no investigation bill")
assert.deepEqual(bill.items.map((i) => i.total).sort((a, b) => a - b), [350, 500])

// nothing can be processed or completed while unpaid
const testId = order().tests[0].id
LabOrderDatabase.updateTestStatus(orderId, testId, "Sample Collected", "tech")
LabOrderDatabase.completeOrder(orderId, "tech")
assert.notEqual(order().tests[0].status, "Sample Collected")
assert.notEqual(order().status, "Completed")
assert.throws(() => RadiologyWorkflowDb.startInvestigation(studyId, "tech"), "an unpaid routine scan was started")

// reception takes the money once, however often the button is pressed
const pay = () => BillingDatabase.recordPayment(bill.id, { amount: 850, paymentMethod: "Cash", collectedBy: "reception", scope: "investigation", idempotencyKey: `LIFE-${bill.id}` })
pay()
pay()
const paid = BillingDatabase.getClaims().find((c) => c.id === bill.id)!
assert.equal(paid.amountPaid, 850)
assert.equal(paid.payments.length, 1)
// the payment itself releases the laboratory order; the scan is released by the billing screen
BillingDatabase.updateRadiologyStudy(studyId, { isPaid: true, paymentStatus: "Paid" } as any)
invalidateLabOrdersCache() // the screens hear these over a BroadcastChannel, which the test shim does not carry
RadiologyWorkflowDb.invalidateCache()
assert.equal(order().billing.status, "Paid")

// only the payer's tests are released
invalidateLabOrdersCache()
assert.equal(LabOrderDatabase.getOrder(other.labOrder!.id)!.billing.status, "Pending", "one patient's payment released another's test")
assert.notEqual(RadiologyWorkflowDb.getStudyById(other.studies[0].id)!.isPaid, true, "one patient's payment released another's scan")

// laboratory: sample, then no completion without a result, then result and verification
LabOrderDatabase.updateTestStatus(orderId, testId, "Sample Collected", "phlebotomist", { sampleCollector: "phlebotomist" })
assert.equal(order().tests[0].status, "Sample Collected")
LabOrderDatabase.completeOrder(orderId, "tech")
assert.notEqual(order().status, "Completed", "an order with no result was completed")
LabOrderDatabase.saveDetailedTestResult(orderId, testId, {
  status: "Result Entered",
  results: { hb: { parameterId: "hb", name: "Haemoglobin", value: "13.2", unit: "g/dL" } as any },
})
LabOrderDatabase.completeOrder(orderId, "tech", "Dr. Pathologist")
assert.equal(order().status, "Completed")
assert.equal(order().tests[0].verifier, "Dr. Pathologist")

// radiology: examination, findings, verification
RadiologyWorkflowDb.startInvestigation(studyId, "radiographer")
RadiologyWorkflowDb.markInvestigationDone(studyId, "radiographer")
RadiologyWorkflowDb.sendInvestigationToReporting(studyId, "radiographer")
RadiologyWorkflowDb.saveReport({ studyId, isFinal: true, specialistName: "Dr. Radiologist", specialistRole: "Radiologist", findings: ["Lungs clear."], impression: ["No acute abnormality."] })
assert.match(String(study().reportStatus || study().status), /final|verified|completed|reported/i)

// the results are the patient's, and reachable the way the doctor's screen reads them
assert.equal(LabOrderDatabase.getOrdersForPatient(UMR)[0].tests[0].results?.hb?.value, "13.2")
const mine = RadiologyWorkflowDb.getStudies().filter((s) => s.umr === UMR)
assert.equal(mine.length, 1)
assert.match(JSON.stringify(mine[0]), /No acute abnormality/)
assert.equal(LabOrderDatabase.getOrdersForPatient("PAT-OTHER").length, 0)

// the order's own history says what happened, in order
const actions = order().history.map((h) => h.action).join(" | ")
assert.match(actions, /Sample Collected[\s\S]*Order Completed/)

console.log("diagnostic lifecycle: all checks passed")
}

main()
