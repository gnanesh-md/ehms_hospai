// Is this record that patient's? One rule for every screen: hospital numbers decide; a name only speaks for a record that carries none.

export interface Who {
  ids?: (string | number | null | undefined)[]
  name?: string | null
}

const PLACEHOLDER = new Set(["", "—", "-", "N/A", "NA", "UNKNOWN", "UMR-UNKNOWN", "NOT RECORDED", "UNDEFINED", "NULL"])
const normId = (value: unknown) => String(value ?? "").trim().toUpperCase()
const cleanIds = (ids: Who["ids"] = []) => ids.map(normId).filter((id) => !PLACEHOLDER.has(id))
export const normPatientName = (name?: string | null) => String(name ?? "").trim().replace(/\s+/g, " ").toLowerCase()
const usableName = (name: string) => name !== "" && name !== "patient" && name !== "unknown" && name !== "unknown patient"

/** For attaching a record (a bill, an order, a result) to a patient. Exact number; exact full name only where one side has no number. */
export function samePatient(record: Who, patient: Who): boolean {
  const mine = cleanIds(record.ids)
  const theirs = cleanIds(patient.ids)
  if (mine.length && theirs.length) return mine.some((id) => theirs.includes(id))
  const name = normPatientName(record.name)
  return usableName(name) && name === normPatientName(patient.name)
}

/** Two different numbers of the same kind (PAT-1 and PAT-2) are two people, whatever they are called. */
export function conflictingIds(a: Who["ids"], b: Who["ids"]): boolean {
  const kind = (id: string) => id.replace(/[-\s]*\d[\d-]*$/, "")
  const left = cleanIds(a)
  const right = cleanIds(b)
  if (left.some((id) => right.includes(id))) return false
  return left.some((x) => right.some((y) => kind(x) === kind(y)))
}

/** The record for a typed or passed-in name, only if exactly one patient has that full name. Two namesakes give nothing. */
export function onlyPatientNamed<T>(name: string | null | undefined, records: T[], nameOf: (r: T) => string | null | undefined, idOf: (r: T) => unknown): T | undefined {
  const wanted = normPatientName(name)
  if (!usableName(wanted)) return undefined
  const found = records.filter((r) => normPatientName(nameOf(r)) === wanted)
  const people = new Set(found.map((r) => normId(idOf(r))).filter((id) => !PLACEHOLDER.has(id)))
  return people.size > 1 ? undefined : found[0]
}
