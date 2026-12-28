import type { ConsultationNoteSummary, TranscriptTurn } from "./medicalVoiceAI"

/**
 * The facts read out of a consultation, as chips the doctor can check. Each fact says how it was understood and points back to the
 * transcript lines it came from. Reviewing a fact (verify, edit, reject) never changes the transcript.
 */
export type FactState = "present" | "denied" | "historical" | "suspected" | "conflicting" | "unverified"
export type FactKind = "symptom" | "history" | "reaction" | "medicine"
/** What a fact counts as once the doctor has had a say. Only the doctor's own action makes one "confirmed". */
export type FactStatus = Exclude<FactState, "present"> | "reported" | "confirmed" | "rejected"
export interface ClinicalFact { id: string; kind: FactKind; state: FactState; label: string; detail?: string; turnIds: string[] }
export type FactVerdict = { verdict: "verified" | "rejected" | "edited"; edited?: string }
export type FactReviews = Record<string, FactVerdict>

export const FACT_STATE: Record<FactState | FactStatus, { icon: string; label: string; cls: string }> = {
  present: { icon: "●", label: "Reported", cls: "bg-[#FEF3C7] text-[#92400E] border-[#FCD34D]" },
  reported: { icon: "●", label: "Reported", cls: "bg-[#FEF3C7] text-[#92400E] border-[#FCD34D]" },
  confirmed: { icon: "✓", label: "Confirmed", cls: "bg-[#DCFCE7] text-[#166534] border-[#86EFAC]" },
  rejected: { icon: "✕", label: "Rejected", cls: "bg-[#F1F5F9] text-[#64748B] border-[#CBD5E1]" },
  denied: { icon: "✕", label: "Denied", cls: "bg-[#F1F5F9] text-[#475569] border-[#CBD5E1]" },
  historical: { icon: "◷", label: "Historical", cls: "bg-[#E0E7FF] text-[#3730A3] border-[#A5B4FC]" },
  suspected: { icon: "◔", label: "Suspected / reported", cls: "bg-[#FFEDD5] text-[#9A3412] border-[#FDBA74]" },
  conflicting: { icon: "⚠", label: "Conflicting", cls: "bg-[#FEE2E2] text-[#991B1B] border-[#FCA5A5]" },
  unverified: { icon: "?", label: "Unverified", cls: "bg-[#F3F4F6] text-[#374151] border-[#D1D5DB] border-dashed" },
}

const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")

/** The transcript lines that mention a term (case-insensitive). The first one is where it was most likely said. */
export function locateTurns(turns: TranscriptTurn[], ...terms: (string | undefined)[]): string[] {
  const needles = terms.map((t) => (t ?? "").trim().toLowerCase()).filter((t) => t.length >= 3)
  if (!needles.length) return []
  return turns.filter((t) => needles.some((n) => t.text.toLowerCase().includes(n))).map((t) => t.id)
}

export function buildFacts(summary: ConsultationNoteSummary, turns: TranscriptTurn[]): ClinicalFact[] {
  const facts: ClinicalFact[] = []
  const denied = new Set(summary.deniedSymptoms.map((d) => d.toLowerCase()))
  const toConfirm = new Set(summary.symptomsToConfirm.map((d) => d.toLowerCase()))
  const seen = new Set<string>()
  const add = (f: ClinicalFact) => { if (!seen.has(f.id)) { seen.add(f.id); facts.push(f) } }

  for (const s of summary.symptoms) {
    const conflict = denied.has(s.term.toLowerCase())
    add({ id: `symptom:${slug(s.term)}`, kind: "symptom", state: conflict ? "conflicting" : "present", label: s.term, detail: [s.onset, s.saidAs].filter(Boolean).join(" · "), turnIds: locateTurns(turns, s.term, s.saidAs) })
  }
  for (const d of summary.deniedSymptoms) {
    add({ id: `symptom:${slug(d)}`, kind: "symptom", state: toConfirm.has(d.toLowerCase()) ? "unverified" : "denied", label: d, detail: toConfirm.has(d.toLowerCase()) ? "Denial read across a list; confirm it" : undefined, turnIds: locateTurns(turns, d) })
  }
  for (const h of summary.historicalSymptoms) add({ id: `symptom:${slug(h)}`, kind: "symptom", state: "historical", label: h, turnIds: locateTurns(turns, h) })
  for (const h of summary.pastHistory) {
    // the label is tidied ("Diabetes (since 5 years)"): look for the words the patient would actually have used
    const stems = h.replace(/\(.*$/, "").split(/\s+/).filter((w) => w.length >= 5 && !/^(chronic|disease|disorder|heart|kidney)$/i.test(w)).map((w) => w.slice(0, 6))
    const exact = locateTurns(turns, h)
    add({ id: `history:${slug(h)}`, kind: "history", state: "historical", label: h, turnIds: exact.length ? exact : locateTurns(turns, ...stems) })
  }
  for (const r of summary.drugReactions) {
    add({ id: `reaction:${slug(r.drug)}`, kind: "reaction", state: "suspected", label: `${r.drug}: ${r.reaction}`, detail: r.when || undefined, turnIds: locateTurns(turns, r.drug, r.saidAs) })
  }
  for (const m of summary.currentMedicines) add({ id: `medicine:${slug(m)}`, kind: "medicine", state: "unverified", label: m, detail: "Said by the patient; not checked against the record", turnIds: locateTurns(turns, m) })
  return facts
}

export function factStatus(fact: ClinicalFact, reviews: FactReviews): FactStatus {
  const v = reviews[fact.id]?.verdict
  if (v === "rejected") return "rejected"
  if (v) return "confirmed"
  return fact.state === "present" ? "reported" : fact.state
}

/** The doctor's verdicts applied: a rejected fact disappears from what the review uses; an edited one takes the doctor's wording. */
export function effectiveLabel(fact: ClinicalFact, reviews: FactReviews): string | null {
  const v = reviews[fact.id]
  if (!v) return fact.label
  if (v.verdict === "rejected") return null
  return v.verdict === "edited" && v.edited?.trim() ? v.edited.trim() : fact.label
}

export function unresolvedSpeakers(turns: TranscriptTurn[]): TranscriptTurn[] {
  return turns.filter((t) => t.basis !== "manual" && t.basis !== "label" && t.basis !== "voice" && t.confidence < 0.5)
}
