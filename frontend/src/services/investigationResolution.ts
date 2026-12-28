/**
 * Says, for each investigation on a doctor's sheet, whether the hospital catalogue can order and bill it as written.
 *
 * Only an exact catalogue item with a tariff goes through by itself. Anything else waits for the doctor, who either picks the catalogue
 * item or sends it unpriced for Reception to price. A price is never guessed for those: priceForTest() matches on parts of a name, so
 * it can put another test's price on an investigation the catalogue does not have.
 */
import {
  matchInvestigationCandidate,
  type InvestigationCatalogueItem,
  type InvestigationMatchResult,
} from "../lib/prescriptionAI"
import type { ParsedLabTest } from "./doctorPortalDb"

export const INVESTIGATION_STATUS_LABEL: Record<InvestigationMatchResult["status"], string> = {
  MATCHED: "In catalogue",
  AMBIGUOUS: "More than one match",
  NOT_IN_CATALOGUE: "Not in catalogue",
  TARIFF_UNAVAILABLE: "No tariff",
  REQUIRES_CONFIRMATION: "Confirm the test",
}

export interface ResolvedInvestigation {
  test: ParsedLabTest
  result: InvestigationMatchResult
  /** The doctor chose to send it without a price. */
  sentUnpriced: boolean
  /** It may not be dispatched yet. */
  blocked: boolean
}

export function resolveInvestigation(
  test: ParsedLabTest,
  catalogue: InvestigationCatalogueItem[],
  /** A catalogue test known by another name (findTestDefinition). Offered for confirmation, never accepted by itself. */
  suggest?: (name: string) => string | undefined,
): ResolvedInvestigation {
  let result = matchInvestigationCandidate(test.name, catalogue)
  if (result.status === "NOT_IN_CATALOGUE" && suggest) {
    const known = suggest(test.name)?.toLowerCase()
    const item = known ? catalogue.find((c) => c.name.toLowerCase() === known) : undefined
    if (item) result = { ...result, status: "REQUIRES_CONFIRMATION", candidates: [item] }
  }
  const sentUnpriced = test.unpriced === true && result.status !== "MATCHED"
  return { test, result, sentUnpriced, blocked: result.status !== "MATCHED" && !sentUnpriced }
}

/** The doctor picked a catalogue item: the order takes its exact name, department and price. */
export function withCatalogueItem(test: ParsedLabTest, item: InvestigationCatalogueItem): ParsedLabTest {
  const price = typeof item.price === "number" && item.price > 0 ? item.price : undefined
  const category = item.category === "Radiology" ? "Radiology" : test.category === "Radiology" ? "Pathology" : test.category
  return { ...test, name: item.name, category, price, unpriced: undefined }
}

/** Send it as written, for Reception to price. */
export function asUnpriced(test: ParsedLabTest): ParsedLabTest {
  return { ...test, unpriced: true, price: undefined }
}

/**
 * The list as it is to be dispatched, and the entries still waiting for the doctor. Matched entries take the catalogue's exact name and
 * price, so what is billed is the item that was matched. Nothing is dropped.
 */
export function prepareForDispatch(
  tests: ParsedLabTest[],
  catalogue: InvestigationCatalogueItem[],
  suggest?: (name: string) => string | undefined,
): { tests: ParsedLabTest[]; blocked: ResolvedInvestigation[] } {
  // A row pasted from a table is "Test<TAB>Sample<TAB>Purpose": only the first column is the test.
  const named = tests.filter((t) => t.name.trim()).map((t) => ({ ...t, name: t.name.split(/\t|\s{3,}/)[0].trim() || t.name.trim() }))
  const resolved = named.map((t) => resolveInvestigation(t, catalogue, suggest))
  return {
    tests: resolved.map((r) => (r.result.status === "MATCHED" && r.result.matched ? withCatalogueItem(r.test, r.result.matched) : r.test)),
    blocked: resolved.filter((r) => r.blocked),
  }
}
