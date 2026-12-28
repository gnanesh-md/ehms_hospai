/**
 * What may be dispatched from a doctor's investigation list, and at what price.
 *   npm run test:investigation-resolution
 */
import assert from "node:assert/strict"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { InvestigationStatusLine } from "../src/components/doctor/InvestigationStatusLine"
import type { InvestigationCatalogueItem } from "../src/lib/prescriptionAI"
import { asUnpriced, prepareForDispatch, resolveInvestigation, withCatalogueItem } from "../src/services/investigationResolution"

const CATALOGUE: InvestigationCatalogueItem[] = [
  { code: "CBC", name: "Complete Blood Count (CBC)", category: "Laboratory", price: 350 },
  { code: "HBA1C", name: "HbA1c", category: "Laboratory", price: 0 },
  { code: "CXR-PA", name: "Chest X-Ray PA View", category: "Radiology", price: 500 },
  { code: "CXR-LAT", name: "Chest X-Ray Lateral View", category: "Radiology", price: 600 },
]
const row = (name: string) => ({ name, category: "Pathology", urgency: "Routine" })
const knownAs = (name: string) => (name.toLowerCase() === "hemogram" ? "Complete Blood Count (CBC)" : undefined)
const html = (name: string) => renderToStaticMarkup(createElement(InvestigationStatusLine, { resolved: resolveInvestigation(row(name), CATALOGUE, knownAs), onChange: () => {} }))
const status = (name: string) => resolveInvestigation(row(name), CATALOGUE, knownAs).result.status

// a catalogue item with a tariff goes through, under its exact name and price
assert.equal(status("cbc"), "MATCHED")
const sent = prepareForDispatch([row("CBC\tBlood\tfever")], CATALOGUE, knownAs)
assert.equal(sent.blocked.length, 0)
assert.deepEqual([sent.tests[0].name, sent.tests[0].price], ["Complete Blood Count (CBC)", 350])
assert.equal(html("CBC"), "")

// everything else waits, and nothing is dropped
assert.equal(status("Chest X-Ray"), "REQUIRES_CONFIRMATION")
assert.equal(status("HbA1c"), "TARIFF_UNAVAILABLE")
assert.equal(status("Serum Unobtainium"), "NOT_IN_CATALOGUE")
assert.equal(status("hemogram"), "REQUIRES_CONFIRMATION")
const held = prepareForDispatch([row("CBC"), row("Chest X-Ray"), row("HbA1c"), row("Serum Unobtainium")], CATALOGUE, knownAs)
assert.equal(held.tests.length, 4)
assert.deepEqual(held.blocked.map((r) => r.test.name), ["Chest X-Ray", "HbA1c", "Serum Unobtainium"])

// the doctor picks one: exact name, department and price
const picked = withCatalogueItem(row("Chest X-Ray"), CATALOGUE[2])
assert.deepEqual([picked.name, picked.category, picked.price], ["Chest X-Ray PA View", "Radiology", 500])
assert.equal(resolveInvestigation(picked, CATALOGUE).blocked, false)

// or sends it as written: no price, and not held again
const written = prepareForDispatch([asUnpriced(row("Serum Unobtainium"))], CATALOGUE)
assert.equal(written.blocked.length, 0)
assert.equal(written.tests[0].unpriced, true)
assert.equal(written.tests[0].price, undefined)

// the screen says why and offers the next step
assert.match(html("Chest X-Ray"), /Confirm the test[\s\S]*Chest X-Ray PA View[\s\S]*Chest X-Ray Lateral View[\s\S]*Send as written/)
assert.match(html("HbA1c"), /No tariff[\s\S]*Send without a price/)
assert.match(html("Serum Unobtainium"), /Not in catalogue/)

console.log("investigation resolution: all checks passed")
