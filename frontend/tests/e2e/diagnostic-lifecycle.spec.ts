/**
 * One laboratory test and one X-ray through the screens: price -> order -> no processing while unpaid -> payment ->
 * sample -> result -> pathologist authorisation / examination -> findings -> finalised report -> the doctor reads both.
 * No AI is used. Throwaway stack only.
 */
import { expect, test, type Browser, type Page } from "@playwright/test"

const ADMIN_PASS = process.env.E2E_ADMIN_PASS
const DOCTOR_PASS = process.env.E2E_DOCTOR_PASS
const DOCTOR_USER = "e2edoc"
const PATIENT_FIRST = `LifeE2e${Date.now().toString(36)}`

test.skip(!ADMIN_PASS || !DOCTOR_PASS, "Set E2E_ADMIN_PASS and E2E_DOCTOR_PASS (throwaway stack only).")
test.describe.configure({ timeout: 300_000 })

test.beforeAll(async ({ request }) => {
  const loginRes = await request.post("/hms-api/api/auth/login", {
    data: { username: "admin", password: ADMIN_PASS, role: "admin" },
  })
  expect(loginRes.ok()).toBeTruthy()
  const state = await request.storageState()
  const csrf = state.cookies.find((c) => c.name === "csrf_token")?.value || ""
  const headers = csrf ? { "X-CSRF-Token": csrf } : {}

  await request.post("/hms-api/api/admin/doctors", {
    headers,
    data: {
      name: "Dr. E2E Tester",
      qualification: "M.D. General Medicine",
      department: "General Medicine",
      room: "Room 1",
      consultation_fee: 300,
      emp_id: "E2E-DOC-1",
      username: DOCTOR_USER,
      password: DOCTOR_PASS,
      verified: true,
    },
  }).catch(() => {})
})

async function signIn(browser: Browser, role: RegExp, user: string, pass: string): Promise<Page> {
  const context = await browser.newContext({ viewport: { width: 1500, height: 950 } })
  const page = await context.newPage()
  await page.goto("/")
  await page.getByRole("option", { name: role }).first().click()
  await page.locator("#login-user").fill(user)
  await page.locator("#login-pass").click()
  await page.locator("#login-pass").fill(pass)
  await page.getByRole("button", { name: /sign in/i }).click()
  await expect(page.getByText("Doctor Workspace").first()).toBeVisible({ timeout: 20_000 })
  return page
}
const asAdmin = (browser: Browser) => signIn(browser, /System Administrator/i, "admin", ADMIN_PASS!)

/** Screens save through the shared store a moment after the click; leaving at once would lose it. */
const leave = async (page: Page) => {
  await page.waitForTimeout(5_000)
  await page.context().close()
}

test("lab test and X-ray: unpaid restriction, payment, results, verification, and the doctor sees them", async ({ browser }) => {
  // 0. Admin sets the two prices; nothing is built in
  const setup = await asAdmin(browser)
  await setup.getByText("Administration", { exact: true }).first().click()
  await setup.getByText("Rates & Charges").first().click()
  for (const [tab, add, name, amount] of [
    [/Laboratory tests/, /\+ Add test/, "Complete Blood Count (CBC)", "350"],
    [/Radiology studies/, /\+ Add study/, "Chest X-Ray PA View", "500"],
  ] as const) {
    await setup.getByRole("button", { name: tab }).click()
    await setup.getByRole("button", { name: add }).click()
    await setup.getByLabel("Name *").fill(name)
    await setup.getByLabel("Amount (₹) *").fill(amount)
    await setup.getByRole("button", { name: "Add", exact: true }).click()
    await expect(setup.getByText(new RegExp(`added: ₹${amount}`))).toBeVisible()
  }
  await leave(setup)

  // 1. Admin/Reception books patient and settles OP bill
  const recCtx = await browser.newContext({ viewport: { width: 1500, height: 950 } })
  const recPage = await recCtx.newPage()
  await recPage.goto("/")
  await recPage.getByRole("option", { name: /System Administrator/i }).first().click()
  await recPage.locator("#login-user").fill("admin")
  await recPage.locator("#login-pass").click()
  await recPage.locator("#login-pass").fill(ADMIN_PASS!)
  await recPage.getByRole("button", { name: /sign in/i }).click()
  await expect(recPage.getByText("Doctor Workspace").first()).toBeVisible({ timeout: 20_000 })

  await recPage.getByText("Reception").first().click()
  await recPage.getByText("Appointments", { exact: true }).first().click()
  await recPage.getByRole("button", { name: /Book New Appointment/ }).click()
  await recPage.getByPlaceholder("e.g. Suresh Bapatla").fill(`${PATIENT_FIRST} Patient`)
  await recPage.locator("input[type=tel]:visible").first().fill("9000000099")
  await recPage.getByPlaceholder("27").fill("36")
  const form = recPage.locator("select:visible")
  await form.nth(1).selectOption("Male")
  // book with this doctor: a visit left unassigned never reaches their queue
  for (const select of await form.all()) {
    // by value: the label carries the doctor's live status, which can change between reading and choosing
    const option = select.locator("option", { hasText: "E2E Tester" })
    if (await option.count()) await select.selectOption(await option.first().evaluate((o: HTMLOptionElement) => o.value))
  }
  await recPage.locator("textarea:visible").fill("Fever and sore throat")
  await recPage.getByRole("button", { name: /Confirm & Send Patient Alert/ }).click()
  await expect(recPage.getByText(/Appointment booked for/).first()).toBeVisible({ timeout: 15_000 })
  await recPage.getByRole("button", { name: /Settle Bill/ }).first().click()
  await recPage.getByRole("button", { name: /Confirm & Pay/ }).click()
  await expect(recPage.getByText(/Admission No/).first()).toBeVisible({ timeout: 15_000 })
  await recPage.waitForTimeout(4_000)
  await recCtx.close()

  // 2. Doctor opens exact patient, prescribes Paracetamol + CBC, dispatches orders
  const docCtx = await browser.newContext({ viewport: { width: 1500, height: 950 } })
  const page = await docCtx.newPage()
  await page.goto("/")
  await page.getByRole("option", { name: /^Doctor\b/ }).first().click()
  await page.locator("#login-user").fill(DOCTOR_USER)
  await page.locator("#login-pass").click()
  await page.locator("#login-pass").fill(DOCTOR_PASS!)
  await page.getByRole("button", { name: /sign in/i }).click()
  await expect(page.getByText("Doctor Workspace").first()).toBeVisible({ timeout: 20_000 })

  await page.getByText("Doctor Workspace").first().click()
  const patientBtn = page.getByText(new RegExp(PATIENT_FIRST)).first()
  if (!(await patientBtn.isVisible().catch(() => false))) {
    const unclaimedTab = page.getByRole("tab", { name: /Unclaimed/ }).first()
    if (await unclaimedTab.isVisible().catch(() => false)) {
      await unclaimedTab.click()
    }
  }
  await patientBtn.click({ timeout: 30_000 })
  await expect(page.getByText(new RegExp(PATIENT_FIRST)).first()).toBeVisible({ timeout: 15_000 })
  await expect(page.getByText(/UMR: PAT-\d+/).first()).toBeVisible({ timeout: 15_000 })

  await page.getByText("Prescription Sheet").first().click()
  await page.locator("textarea:visible").first().fill(
    "Diagnosis: Acute pharyngitis\n\nRx:\nParacetamol 650mg TDS 5 days\n\nInvestigations:\nComplete Blood Count (CBC)\nChest X-Ray PA View\n\nAdvice: hydration and rest",
  )
  await expect(page.getByText("Paracetamol").first()).toBeVisible({ timeout: 10_000 })
  await expect(page.getByText("Complete Blood Count (CBC)").first()).toBeVisible({ timeout: 10_000 })
  await expect(page.getByText("Chest X-Ray PA View").first()).toBeVisible({ timeout: 10_000 })

  await page.getByText("Review & Send").first().click()
  // an investigation the throwaway catalogue has no tariff for waits until the doctor says to send it anyway
  const unresolved = page.getByRole("button", { name: /Send without a price|Send as written/ })
  await page.waitForTimeout(1_500) // the imaging catalogue loads a moment after the screen
  for (let i = 0; i < 4 && (await unresolved.count()) > 0; i++) await unresolved.first().click()
  const sendBoth = page.getByRole("button", { name: /Send both|Send all pending/ }).first()
  await expect(sendBoth).toBeVisible({ timeout: 20_000 })
  await expect(sendBoth).toBeEnabled({ timeout: 20_000 })
  await sendBoth.click()

  await expect(sendBoth).toBeDisabled({ timeout: 15_000 })
  await leave(page)

  // 3. Unpaid: the laboratory offers no sample draw
  const unpaid = await asAdmin(browser)
  await unpaid.getByText("Laboratory", { exact: true }).first().click()
  await unpaid.getByRole("button", { name: /Orders & Phlebotomy/ }).click()
  const labRow = unpaid.locator("tr", { hasText: PATIENT_FIRST })
  await expect(labRow).toContainText("Bill at Billing Section")
  await expect(labRow.getByRole("button", { name: /Draw Sample|Enter Results/ })).toHaveCount(0)
  await unpaid.getByText("Radiology", { exact: true }).first().click()
  await expect(unpaid.getByText(new RegExp(PATIENT_FIRST)).locator("visible=true").first()).toBeVisible()

  // 4. Reception takes the money for both at once
  await unpaid.getByText("Billing", { exact: true }).first().click()
  await unpaid.getByText("Investigation Billing", { exact: true }).first().click()
  await unpaid.getByText(new RegExp(PATIENT_FIRST)).locator("visible=true").first().click()
  await unpaid.getByRole("button", { name: /Collect Payment \(₹850\) & Release/ }).click()
  await expect(unpaid.getByText(/Payment collected/).first()).toBeVisible()
  await leave(unpaid)

  // 5. Laboratory: sample, result, authorisation
  const lab = await asAdmin(browser)
  await lab.getByText("Laboratory", { exact: true }).first().click()
  await lab.getByRole("button", { name: /Orders & Phlebotomy/ }).click()
  await lab.locator("tr", { hasText: PATIENT_FIRST }).getByRole("button", { name: /Draw Sample/ }).click()
  await lab.getByRole("button", { name: "Enter Results" }).click()
  await lab.getByPlaceholder("Enter value...").first().fill("13.2")
  await lab.getByRole("button", { name: /Submit for Pathologist Review/ }).click()

  // submitted is not released: the test waits for the pathologist and no report exists yet
  await expect(lab.getByText("Status: Result Entered")).toBeVisible()
  await expect(lab.getByText(/Status: (Completed|Verified)/)).toHaveCount(0)
  await lab.getByRole("button", { name: /Diagnostic Reports/ }).click()
  await expect(lab.getByText(new RegExp(PATIENT_FIRST))).toHaveCount(0)
  await lab.getByRole("button", { name: /Lab Workbench/ }).click()
  await lab.getByRole("button", { name: "Pathologist Review & Approval" }).click()
  await lab.getByText(new RegExp(PATIENT_FIRST)).locator("visible=true").first().click()
  // nothing is signed without a name
  await lab.getByRole("button", { name: "Authorize & Finalize Report" }).click()
  await expect(lab.getByText("Enter the authorizing pathologist's name before signing.")).toBeVisible()
  await lab.getByLabel("Authorizing pathologist").fill("Dr. Path Synthetic")
  await lab.getByRole("button", { name: "Authorize & Finalize Report" }).click()
  await expect(lab.getByText(/authorized & signed by Dr\. Path Synthetic/)).toBeVisible()
  await leave(lab)

  // 6. Radiology: the scan does not start until a person has made the safety checks
  const rad = await asAdmin(browser)
  await rad.getByText("Radiology", { exact: true }).first().click()
  await rad.getByText("Scanning Operations", { exact: true }).first().click()
  const scanRow = rad.locator("tr", { hasText: PATIENT_FIRST }).filter({ has: rad.getByRole("button", { name: "Open" }) })
  await scanRow.getByRole("button", { name: "Scan", exact: true }).click()
  await expect(rad.getByText("Complete the pre-procedure safety checks before starting this scan.")).toBeVisible()
  await expect(scanRow).toContainText("Ready to Start")
  await rad.getByRole("button", { name: "Verify All" }).click()
  await rad.getByRole("button", { name: /Start Scanning →/ }).click()
  await rad.getByRole("button", { name: /Mark as Completed →/ }).click()
  await rad.getByRole("button", { name: "Mark as Completed", exact: true }).click()
  await rad.getByRole("button", { name: /Send to Reporting Workspace/ }).click()
  await rad.waitForTimeout(3_000)
  await rad.getByText("Reporting Workspace", { exact: true }).first().click()
  await rad.getByText(new RegExp(PATIENT_FIRST)).locator("visible=true").first().click()
  await rad.getByPlaceholder("Enter radiological findings...").fill("Synthetic finding: lungs clear.")
  // the signed impression is the reporter's own or there is none
  await rad.getByRole("button", { name: "Finalize Report" }).click()
  await expect(rad.getByText("Validation Error: Please enter the impression before finalizing the report.")).toBeVisible()
  await rad.getByPlaceholder("Enter diagnostic impression...").fill("Synthetic impression: no acute abnormality.")
  await rad.getByRole("button", { name: "Finalize Report" }).click()
  await rad.waitForTimeout(3_000)
  await leave(rad)

  // 7. The doctor reads both results
  const doc = await signIn(browser, /^Doctor\b/, DOCTOR_USER, DOCTOR_PASS!)
  await doc.getByText("Doctor Workspace").first().click()
  await expect(doc.getByText(new RegExp(`Results ready — ${PATIENT_FIRST}`)).first()).toBeVisible()
  await doc.getByRole("button", { name: "Review results" }).first().click()
  await doc.waitForTimeout(3_000)
  await doc.getByRole("button", { name: /View Reports/ }).first().click()
  await expect(doc.getByRole("button", { name: "Reports (2)" })).toBeVisible()
  await expect(doc.getByText("13.2 g/dL").first()).toBeVisible()
  await expect(doc.getByText(/awaiting verification/)).toHaveCount(0)
  await expect(doc.getByText("Synthetic impression: no acute abnormality.")).toBeVisible()
  await expect(doc.getByText("Synthetic finding: lungs clear.")).toBeVisible()
  await doc.getByText("Unified Timeline").first().click()
  await expect(doc.getByRole("heading", { name: "Unified visit timeline" })).toBeVisible()
  await expect(doc.getByText(/Diagnostic Orders Placed/).first()).toBeVisible()
  await expect(doc.getByRole("button", { name: "Try again" })).toHaveCount(0)
  await leave(doc)

  // 8. Patient 360° shows the same two results
  const p360 = await asAdmin(browser)
  await p360.getByRole("complementary", { name: "Main navigation" }).getByText("Hosp AI", { exact: true }).click()
  await p360.getByText("Patient 360°", { exact: true }).first().click()
  await p360.getByLabel("Search patient by ID, name or mobile number").fill("PAT-100001")
  await p360.getByRole("button", { name: "Search", exact: true }).click()
  await p360.getByRole("tab", { name: /Lab/ }).first().click()
  for (const test_ of ["Complete Blood Count (CBC)", "Chest X-Ray PA View"])
    await expect(p360.locator("tr", { hasText: test_ })).toContainText("Available")
})
