/**
 * Cancelling a pending AI review tells the server, and keeps the rules engine's findings.
 *   npm run test:review-cancel
 */
import assert from "node:assert/strict"
import { requestCaseReview, type CaseReviewInput } from "../src/services/smartrx"

const calls: string[] = []
const controller = new AbortController()
;(globalThis as any).fetch = async (url: string, init?: { method?: string }) => {
  calls.push(`${init?.method || "GET"} ${String(url).replace(/^.*\/api\//, "/api/")}`)
  const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } })
  if (String(url).endsWith("/cancel")) return json({ cancelled: true })
  if (String(url).endsWith("/case-review")) {
    queueMicrotask(() => controller.abort())
    return json({ status: "pending", session_id: "abc", deterministic: { ran: true, alerts: [] }, conclusion: "Rules ran." })
  }
  return json({ ai_status: "pending" })
}

const input = { patient: {}, diagnosis: "Fever", medicines: [{ name: "Paracetamol" }] } as unknown as CaseReviewInput

async function run() {
  const review = await requestCaseReview(input, { intervalMs: 5, signal: controller.signal })
  assert.equal(review.reason, "cancelled")
  assert.equal(review.deterministic.ran, true)
  assert.ok(calls.includes("POST /api/smartrx/case-review/abc/cancel"), calls.join(" | "))
  console.log("review cancel: all checks passed")
}
run().catch((err) => {
  console.error(err)
  process.exit(1)
})
