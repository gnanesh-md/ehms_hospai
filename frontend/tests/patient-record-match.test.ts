/**
 * A record number or name that only contains another's must never pull in that patient's visits or bills.
 *   npm run test:patient-record-match
 */
import "./shim"
import assert from "node:assert/strict"
import { BillingDatabase } from "../src/services/billingDb"
import { ErDatabase } from "../src/services/erDb"

const visit = (id: number, patient_id: string, patient_name: string, patient_phone: string) => ({ id, patient_id, patient_name, patient_phone })
const visits = [
  visit(1, "PAT-1", "Anil", "9000000001"),
  visit(2, "PAT-12", "Anil Kumar", "9000000012"),
  visit(3, "ER-PAT-7", "Anil", "9000000001"), // the same person under an emergency number
  visit(4, "PAT-9", "Sunita", "9000000001"), // a relative on the same phone
]
ErDatabase.getVisits = (() => visits) as typeof ErDatabase.getVisits
assert.deepEqual(ErDatabase.getVisitsByPatient("PAT-1", "Anil", "9000000001").map((v) => v.id), [1, 3])
assert.deepEqual(ErDatabase.getVisitsByPatient("PAT-12", "Anil Kumar").map((v) => v.id), [2])

const bill = (id: string, patientId: string, due: number) => ({
  id, invoiceNo: `INV-${id}`, patientId, mrn: patientId, patientName: id, department: "Inpatient", status: "Draft", items: [], payments: [],
  totalAmount: due, balanceDue: due, patientPortion: due, insurancePortion: 0, amountPaid: 0,
})
BillingDatabase.getClaims = (() => [bill("A", "PAT-100", 500), bill("B", "PAT-1001", 9000)]) as any
BillingDatabase.getDepartmentCharges = (() => []) as any
assert.equal(BillingDatabase.getInpatientFinancialClearance("PAT-100").balanceDue, 500)

console.log("patient record matching: all checks passed")
