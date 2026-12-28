/**
 * The consultation scribe on a recorded synthetic consultation. Fixture checks of the rule-based extraction only: no speech recognition
 * and no language model is run, so they say nothing about live extraction.
 *   npm run test:consultation-scribe
 */
import "./shim"
import assert from "node:assert/strict"
import { buildFacts, effectiveLabel, factStatus, type FactReviews } from "../src/lib/clinicalFactsView"
import { diarizeWhisperSegments, parsePastedConsultation, summariseConsultation } from "../src/lib/medicalVoiceAI"
import { cleanDictation } from "../src/utils/dictationText"

const turns = parsePastedConsultation(
  [
    "Doctor: What brings you in today?",
    "Patient: I have fever and cough since 3 days.",
    "Patient: I had chest pain last year but not now.",
    "Doctor: Any vomiting?",
    "Patient: No.",
    "Patient: I have had diabetes for 5 years. My father has asthma.",
    "Patient: I take Metformin. I got rashes after taking Amoxicillin as a child.",
    "Patient: What if I get breathlessness at night?",
    "Doctor: If you get a headache, come back immediately.",
    "Doctor: On examination the throat is congested, temperature 101 F, BP 130/80.",
    "Doctor: My provisional assessment is viral upper respiratory infection.",
    "Doctor: Drink plenty of fluids and take rest.",
    "Doctor: Come back after 5 days.",
  ].join("\n"),
)
const before = JSON.stringify(turns)
const s = summariseConsultation(turns, {})
const facts = buildFacts(s, turns)
const fact = (id: string) => {
  const f = facts.find((x) => x.id === id)
  assert.ok(f, `no fact ${id} in ${facts.map((x) => x.id).join(", ")}`)
  return f
}

// presenting symptoms and their duration
assert.deepEqual(s.symptoms.map((x) => [x.term, x.onset]), [["Fever", "since 3 days"], ["Cough", "since 3 days"]])
// denied, historical; a hypothetical question and a conditional instruction are not findings
assert.deepEqual(s.deniedSymptoms, ["Vomiting"])
assert.deepEqual(s.historicalSymptoms, ["Chest pain"])
assert.ok(!/Chest pain|Breathlessness|Headache/.test(s.chiefComplaint), s.chiefComplaint)
assert.ok(!facts.some((f) => /breathlessness|headache/i.test(f.label)))
// history is the patient's own, not a relative's
assert.deepEqual(s.pastHistory, ["Diabetes (since 5 years)"])
// medicines, allergy, examination, vitals, diagnosis, plan, follow-up
assert.deepEqual(s.currentMedicines, ["Metformin"])
assert.match(s.allergiesMentioned.join(" "), /Amoxicillin.*not yet confirmed/)
assert.match(s.doctorObservations.join(" "), /throat is congested.*101.*130\/80/)
assert.match(s.assessment, /viral upper respiratory infection/)
assert.match(s.advice.join(" "), /fluids/)
assert.match(s.followUp, /come back immediately.*Come back after 5 days/)

// every fact points back to the transcript, which is never changed
for (const f of facts) assert.ok(f.turnIds.length > 0, `no transcript line for ${f.id}`)
assert.equal(JSON.stringify(turns), before)

// statuses: nothing said by the patient is "confirmed" until the doctor says so
const none: FactReviews = {}
assert.deepEqual(
  ["symptom:fever", "symptom:vomiting", "symptom:chest-pain", "reaction:amoxicillin", "medicine:metformin"].map((id) => factStatus(fact(id), none)),
  ["reported", "denied", "historical", "suspected", "unverified"],
)
assert.ok(!facts.some((f) => factStatus(f, none) === "confirmed"))

// the doctor's correction stands, including after the conversation is read again
const reviews: FactReviews = { "symptom:fever": { verdict: "verified" }, "medicine:metformin": { verdict: "edited", edited: "Metformin 500 mg" }, "symptom:cough": { verdict: "rejected" } }
const again = buildFacts(summariseConsultation(turns, {}), turns)
const by = (id: string) => again.find((f) => f.id === id)!
assert.equal(factStatus(by("symptom:fever"), reviews), "confirmed")
assert.equal(effectiveLabel(by("medicine:metformin"), reviews), "Metformin 500 mg")
assert.equal(factStatus(by("symptom:cough"), reviews), "rejected")
assert.equal(effectiveLabel(by("symptom:cough"), reviews), null)

// a current complaint that mentions the past stays current
const current = (line: string) => summariseConsultation(parsePastedConsultation(`Doctor: Tell me.\nPatient: ${line}`), {}).symptoms.map((x) => x.term)
assert.deepEqual(current("Cough since last month."), ["Cough"])
assert.deepEqual(current("Fever started two days back."), ["Fever"])
assert.deepEqual(current("I had headaches previously and they are back again now."), ["Headache"])

// a condition said both ways: today's denial stands over last year's history
const both = summariseConsultation(parsePastedConsultation("Doctor: Tell me.\nPatient: I had fever last year.\nPatient: No fever now."), {})
assert.ok(both.deniedSymptoms.includes("Fever") && !both.symptoms.length)

// Whisper timestamped segment diarization & clinical dictation normalisation
const segTurns = diarizeWhisperSegments(
  [
    { start: 0.2, end: 2.1, text: "What brings you in today?" },
    { start: 3.1, end: 6.4, text: "I have fever and cough for three days." },
  ],
  10,
  cleanDictation,
)
assert.equal(segTurns.length, 2)
assert.equal(segTurns[0].speaker, "doctor")
assert.equal(segTurns[0].atMs, 10200)
assert.equal(segTurns[1].speaker, "patient")
assert.equal(segTurns[1].atMs, 13100)
assert.equal(cleanDictation("e g f r 42, creatinine 2.8 mg per dl, h b 11.2 g per dl, avoid n s a i d s"), "eGFR 42, creatinine 2.8 mg/dL, Hb 11.2 g/dL, avoid NSAIDs")

console.log("consultation scribe fixtures: all checks passed")
