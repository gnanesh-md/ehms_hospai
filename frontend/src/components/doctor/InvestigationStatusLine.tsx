import { INVESTIGATION_STATUS_LABEL, asUnpriced, withCatalogueItem, type ResolvedInvestigation } from "../../services/investigationResolution"
import type { ParsedLabTest } from "../../services/doctorPortalDb"

/** Under one investigation: whether the catalogue can order it, and what the doctor can do when it cannot. Says nothing when it can. */
export function InvestigationStatusLine({
  resolved,
  onChange,
}: {
  resolved: ResolvedInvestigation
  onChange?: (test: ParsedLabTest) => void
}) {
  const { test, result, sentUnpriced } = resolved
  const { status, candidates } = result
  if (!test.name.trim() || status === "MATCHED") return null
  if (sentUnpriced) {
    return <p className="mt-0.5 text-[11px] font-semibold text-[#475569]">{INVESTIGATION_STATUS_LABEL[status]} · will be sent unpriced, for Reception to price</p>
  }
  const help = {
    AMBIGUOUS: "Choose the one you mean.",
    NOT_IN_CATALOGUE: "Correct the name, pick it from the list, or send it as written.",
    TARIFF_UNAVAILABLE: "No price is set for it in Rates & Charges.",
    REQUIRES_CONFIRMATION: "Is it one of these?",
  }[status]
  const button = "rounded border border-[#CBD5E1] bg-white px-1.5 py-0.5 text-[11px] font-semibold text-[#1E3A8A] cursor-pointer hover:bg-[#EFF6FF]"
  return (
    <div className="mt-0.5 text-[11px]" role="status">
      <span className="font-bold text-[#92400E]">{INVESTIGATION_STATUS_LABEL[status]}.</span> <span className="text-[#475569]">{help}</span>
      {onChange && (
        <div className="mt-1 flex flex-wrap gap-1">
          {status !== "TARIFF_UNAVAILABLE" &&
            candidates.map((item) => (
              <button key={item.name} type="button" className={button} onClick={() => onChange(withCatalogueItem(test, item))}>
                {item.name}
              </button>
            ))}
          <button type="button" className={`${button} !text-[#92400E]`} onClick={() => onChange(asUnpriced(result.status === "TARIFF_UNAVAILABLE" && result.matched ? withCatalogueItem(test, result.matched) : test))}>
            {status === "TARIFF_UNAVAILABLE" ? "Send without a price" : "Send as written"}
          </button>
        </div>
      )}
    </div>
  )
}
