// What a SmartRx review could NOT assess, in one place. Every line comes from a field the server returned; nothing here is filled in.
import type { CaseReview } from "../services/smartrx"

export function reviewLimitations(review: CaseReview, investigationsOrdered: string[] = []): string[] {
  const out: string[] = []
  const det = review.deterministic
  if (!det?.ran) out.push("The rules-based safety check did not run.")
  else if (det.check_status && det.check_status !== "complete")
    out.push(`The rules-based safety check was incomplete: ${(det.partial_reasons ?? []).join(", ") || det.check_status}.`)
  if (review.status !== "ok") out.push("There is no AI assessment of the medicines, conditions or alternatives.")
  if (review.dataset && !review.dataset.available) out.push("The SmartRx dataset could not be read.")
  if (review.dataset?.unmatched?.length) out.push(`Not matched to a known active ingredient: ${review.dataset.unmatched.join(", ")}.`)
  const unknown = Object.entries(review.context ?? {}).filter(([, v]) => v.state === "unknown").map(([k]) => k.replace(/_/g, " "))
  if (unknown.length) out.push(`Nothing on file (unknown, not normal): ${unknown.join(", ")}.`)
  if (review.concerns?.some((c) => c.claim_check === "not_run")) out.push("Some statements were not re-checked against their source.")
  if (review.alternatives?.some((a) => a.safety_checked === false)) out.push("Some suggested alternatives were not fully safety-checked.")
  const rows = review.investigation_reviews
  const unassessed = rows ? rows.filter((r) => r.assessment === "not_assessed").map((r) => r.test) : investigationsOrdered
  if (review.status === "ok" && unassessed.length) out.push(`Ordered investigations with no assessment: ${unassessed.join(", ")}.`)
  return out
}
