/**
 * Who pays a bill. A payer is only what somebody recorded: a bill with none is UNKNOWN, never assumed to be self-pay
 * and never given an insurer.
 */
export const SELF_PAY = "Self-Pay"
export const PAYER_NOT_RECORDED = "Not recorded"

export type PayerClass = "SELF_PAY" | "INSURANCE" | "CORPORATE" | "GOVERNMENT_SCHEME" | "UNKNOWN"

const GOVERNMENT_SCHEME = /\b(pm-?jay|ayushman|cghs|echs|esic?|aarogyasri)\b/i

const normalise = (value?: string | null) => (value || "").trim().toLowerCase().replace(/[\s_-]+/g, " ")

export function payerClass(provider?: string | null, paymentType?: string | null): PayerClass {
  const name = normalise(provider)
  if (name === "self pay") return "SELF_PAY"
  if (!name || name === normalise(PAYER_NOT_RECORDED)) return "UNKNOWN"
  if (paymentType === "Corporate") return "CORPORATE"
  if (paymentType === "Government Scheme" || GOVERNMENT_SCHEME.test(provider || "")) return "GOVERNMENT_SCHEME"
  return "INSURANCE"
}

/** Somebody other than the patient is recorded as paying: an insurer, a company or a government scheme. */
export function hasSponsor(provider?: string | null): boolean {
  const payer = payerClass(provider)
  return payer !== "SELF_PAY" && payer !== "UNKNOWN"
}
