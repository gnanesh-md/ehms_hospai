import assert from "node:assert/strict"
import { conflictingIds, onlyPatientNamed, samePatient } from "../src/lib/patientMatch"
import { latestOnly } from "../src/lib/latestOnly"

const ravi = { ids: ["PAT-100", "MRN-7"], name: "Ravi Kumar" }
assert.ok(samePatient({ ids: ["pat-100"] }, ravi))
assert.ok(!samePatient({ ids: ["PAT-1001"], name: "Ravi Kumar" }, ravi))     // a namesake with another number
assert.ok(samePatient({ ids: ["", "N/A"], name: " ravi  kumar " }, ravi))    // an old record with no number
assert.ok(!samePatient({ name: "Ravi" }, ravi))                              // part of a name is not a name
assert.ok(!samePatient({ name: "" }, { name: "" }))
assert.ok(!samePatient({ name: "Unknown" }, { name: "Unknown" }))

assert.ok(conflictingIds(["PAT-1"], ["PAT-2"]))
assert.ok(!conflictingIds(["ADM-9"], ["PAT-2"]))
assert.ok(!conflictingIds(["PAT-1", "ADM-9"], ["PAT-1"]))
assert.ok(!conflictingIds([], ["PAT-2"]))

const rows = [{ id: "PAT-1", name: "Asha Rao" }, { id: "PAT-2", name: "Asha Rao" }, { id: "PAT-3", name: "Meena Das" }]
const byName = (name: string) => onlyPatientNamed(name, rows, (r) => r.name, (r) => r.id)
assert.equal(byName("Asha Rao"), undefined)
assert.equal(byName("meena das")?.id, "PAT-3")
assert.equal(byName("Meena"), undefined)

// two loads: the slow first reply arrives after the second began and is refused
const begin = latestOnly()
const first = begin()
assert.ok(first())
const second = begin()
assert.ok(!first() && second())

console.log("patient match: ok")
