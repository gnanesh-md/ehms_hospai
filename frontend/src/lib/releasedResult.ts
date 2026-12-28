/**
 * Says whether an investigation the server lists as ordered has since been released by the department.
 *
 * The laboratory and radiology desks keep results in their own workflow and do not write them back to the server's order rows, so a
 * verified test would otherwise read "Pending" for good. A result counts only for the order it can belong to: same patient (the caller
 * passes that patient's orders and studies), same test name, and released after this order was placed, so an earlier result never
 * answers a repeat order.
 */
type OrderRow = { test_name?: string | null; created_at?: string | null }
type LabOrderLike = { tests: { name: string; status: string; verifiedAt?: string }[] }
type StudyLike = { study: string; reportStatus?: string; finalizedAt?: string }

const name = (v: unknown) => String(v ?? "").trim().toLowerCase()

/** Server timestamps without an offset are UTC. */
function epoch(v: string | null | undefined): number {
  const s = String(v ?? "").trim().replace(" ", "T")
  if (!s) return NaN
  return Date.parse(/([zZ]|[+-]\d{2}:?\d{2})$/.test(s) ? s : `${s}Z`)
}

export function releasedAt(row: OrderRow, labOrders: LabOrderLike[], studies: StudyLike[]): string | undefined {
  const ordered = epoch(row.created_at)
  const test = name(row.test_name)
  if (!test || Number.isNaN(ordered)) return undefined
  const released = [
    ...labOrders.flatMap((o) => o.tests.filter((t) => name(t.name) === test && (t.status === "Completed" || t.status === "Verified")).map((t) => t.verifiedAt)),
    ...studies.filter((s) => name(s.study) === test && (s.reportStatus === "Finalized" || s.reportStatus === "Final")).map((s) => s.finalizedAt),
  ]
  return released.find((at) => epoch(at) >= ordered)
}
