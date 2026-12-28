import { releasedAt } from "../src/lib/releasedResult"
let failed = 0
const check = (n: string, ok: boolean) => { console.log(`${ok ? "PASS" : "FAIL"}  ${n}`); if (!ok) failed++ }
const order = { test_name: "Complete Blood Count (CBC)", created_at: "2026-12-24 04:45:00" }
const lab = (status: string, verifiedAt?: string) => [{ tests: [{ name: "Complete Blood Count (CBC)", status, verifiedAt }] }]
check("a verified test releases its order", releasedAt(order, lab("Completed", "2026-12-24T05:00:00Z"), []) === "2026-12-24T05:00:00Z")
check("a result awaiting the pathologist releases nothing", releasedAt(order, lab("Result Entered", "2026-12-24T05:00:00Z"), []) === undefined)
check("an earlier result does not answer a later order", releasedAt(order, lab("Completed", "2026-12-23T05:00:00Z"), []) === undefined)
check("another test's result does not count", releasedAt({ ...order, test_name: "Lipid Profile" }, lab("Completed", "2026-12-24T05:00:00Z"), []) === undefined)
const scan = { test_name: "Chest X-Ray PA View", created_at: "2026-12-24 04:45:00" }
check("a signed report releases its scan", releasedAt(scan, [], [{ study: "Chest X-Ray PA View", reportStatus: "Finalized", finalizedAt: "2026-12-24T05:00:00Z" }]) !== undefined)
check("a draft report releases nothing", releasedAt(scan, [], [{ study: "Chest X-Ray PA View", reportStatus: "Draft", finalizedAt: "2026-12-24T05:00:00Z" }]) === undefined)
if (failed) { console.log(`\n${failed} FAILED`); process.exit(1) }
console.log("\nall passed")
