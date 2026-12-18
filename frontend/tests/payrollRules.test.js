import assert from "node:assert/strict"
import test from "node:test"

const rules = await import("../src/departments/hr/payroll/payrollRules.js")

const baseRow = (values = {}) => ({
	name: "row-1", employee: "EMP-1", employee_name: "Arun K", department: "Cutting", salary_mode: "Cash", method: "Wages",
	shift_count: 6, shift_rate: 500, shift_amount: 3000, piece_amount: 0, salary_amount: 3000,
	pf: 200, esi: 20, welfare_fund: 0, canteen: 0, canteen_amount: 0, hostel_amount: 0,
	advance: 0, advance_balance: 0, leave: 0, other_deductions: 0, via_cash: 0, add_to_pay_later: 0,
	other_additions: 0, advance_addition: 0, ot_addition: 0, from_pay_later: 0, pay_later_balance: 0, pay_later: 0,
	issues: "", ...values,
})
const withIssues = (row) => ({ ...row, issueList: rules.rowIssues(row, false) })

test("calculateRow mirrors the server calculate_row", () => {
	const row = rules.calculateRow(baseRow({ canteen: 1, canteen_amount: 150, hostel_amount: 0, advance: 100, other_additions: 50, ot_addition: 25 }))
	assert.equal(row.total_deductions, 200 + 20 + 150 + 100)
	assert.equal(row.total_additions, 75)
	assert.equal(row.net_amount, 3000 + 75 - 470)
	assert.equal(rules.calculateRow(baseRow({ canteen: 0, canteen_amount: 150 })).total_deductions, 220)
})

test("mergeRow mirrors update_edited_wages", () => {
	const server = baseRow()
	assert.equal(rules.mergeRow(server, { shift_count: 7 }).shift_amount, 3500)
	assert.equal(rules.mergeRow(server, { shift_count: 7 }).salary_amount, 3500)
	assert.equal(rules.mergeRow(server, { shift_count: 7, shift_amount: 4000 }).salary_amount, 4000)
	assert.equal(rules.mergeRow(server, { piece_amount: 250 }).salary_amount, 3250)
	assert.equal(rules.mergeRow(server, { salary_amount: 3100 }).salary_amount, 3100)
	assert.equal(rules.mergeRow(server, { shift_count: 6 }).salary_amount, 3000)
	assert.equal(rules.mergeRow(server, { shift_count: 7 }).net_amount, 3500 - 220)
})

test("editable fields follow the server EDITABLE_FIELDS, with hostel open in Draft", () => {
	const draft = rules.editableFields("Draft")
	assert.ok(rules.WAGE_FIELDS.every((field) => draft.includes(field)))
	for (const field of ["canteen", "canteen_amount", "hostel_amount"]) assert.ok(draft.includes(field))
	assert.ok(!draft.includes("advance"))
	assert.deepEqual(rules.editableFields("PF Pending", { isApprover: false }), [])
	assert.deepEqual(rules.editableFields("PF Pending", { isApprover: true }), rules.WAGE_FIELDS)
	assert.deepEqual(rules.editableFields("PF Approved"), rules.DEDUCTION_FIELDS)
	assert.ok(!rules.canEdit("PF Approved", "shift_count"))
	for (const status of ["Review", "Submitted", "Cancelled"]) assert.deepEqual(rules.editableFields(status, { isApprover: true }), [])
	assert.ok(rules.canEdit("Draft", "hostel_amount"))
})

test("status maps to step and reachable steps", () => {
	assert.equal(rules.stepForStatus("Draft"), "wages")
	assert.equal(rules.stepForStatus("PF Pending"), "pf")
	assert.equal(rules.stepForStatus("PF Approved"), "deductions")
	assert.equal(rules.stepForStatus("Review"), "review")
	assert.equal(rules.stepForStatus("Submitted"), "done")
	assert.equal(rules.stepForStatus("Cancelled"), "done")
	assert.deepEqual(rules.reachableSteps("Draft"), ["wages", "pf"])
	assert.deepEqual(rules.reachableSteps("PF Pending"), ["wages", "pf"])
	assert.deepEqual(rules.reachableSteps("PF Approved"), ["wages", "pf", "deductions"])
	assert.deepEqual(rules.reachableSteps("Submitted"), ["wages", "pf", "deductions", "review"])
})

test("previewIssues uses the server wording", () => {
	assert.deepEqual(rules.previewIssues(rules.calculateRow(baseRow())), [])
	const overAdvance = rules.calculateRow(baseRow({ advance: 4000, advance_balance: 5000 }))
	assert.deepEqual(rules.previewIssues(overAdvance), ["Net amount is 0 or less"])
	const overBalance = rules.calculateRow(baseRow({ advance: 500, advance_balance: 100 }))
	assert.deepEqual(rules.previewIssues(overBalance), ["Advance deduction more than balance 100"])
	const both = rules.calculateRow(baseRow({ canteen: 1, canteen_amount: 100, hostel_amount: 200 }))
	assert.deepEqual(rules.previewIssues(both), [])
	const bank = rules.calculateRow(baseRow({ salary_mode: "Bank", bank_account_status: "Pending" }))
	assert.ok(rules.previewIssues(bank).includes("Bank account not approved"))
	const zero = rules.calculateRow(baseRow({ salary_amount: 220 }))
	assert.deepEqual(rules.previewIssues(zero), ["Net amount is 0 or less"])
	assert.deepEqual(rules.previewIssues(rules.calculateRow(baseRow({ salary_amount: 220, pay_later: 1 }))), ["Net amount is 0 or less"])
	assert.deepEqual(rules.previewIssues(rules.calculateRow(baseRow({ salary_amount: 221 }))), [])
})

test("rowIssues keeps server-only issues while a row has edits", () => {
	const row = rules.calculateRow(baseRow({ issues: "Net pay below 1\nAlready has salary slip SS-1 in this period", canteen: 1, canteen_amount: 100, hostel_amount: 200 }))
	assert.deepEqual(rules.rowIssues(row, false), ["Net pay below 1", "Already has salary slip SS-1 in this period"])
	assert.deepEqual(rules.rowIssues(row, true), ["Already has salary slip SS-1 in this period"])
})

test("bulk canteen and hostel apply to every ticked row", () => {
	const rows = [baseRow({ name: "a", canteen: 1 }), baseRow({ name: "b", hostel_amount: 300, canteen: 0 }), baseRow({ name: "c", canteen: 1, canteen_amount: 90 })].map(rules.calculateRow)
	const canteen = rules.applyBulk(rows, "canteen", 120, { status: "Draft" })
	assert.deepEqual([...canteen.changes.keys()], ["a", "c"])
	assert.deepEqual(canteen.skipped.map((row) => row.name), ["b"])
	assert.deepEqual(canteen.changes.get("a"), { canteen_amount: 120 })
	const hostel = rules.applyBulk(rows, "hostel", 450, { status: "Draft" })
	assert.deepEqual([...hostel.changes.keys()], ["a", "b", "c"])
	assert.equal(rules.applyBulk(rows, "hostel", 450, { status: "Review" }).changes.size, 0)
})

test("bulk advance, full balance and via cash cap at the salary", () => {
	const rows = [baseRow({ name: "a", advance_balance: 5000, employee_via_cash: 1 }), baseRow({ name: "b", salary_amount: 500, advance_balance: 100, employee_via_cash: 1 })].map(rules.calculateRow)
	const advance = rules.applyBulk(rows, "advance", 1000, { status: "PF Approved" })
	assert.deepEqual([...advance.changes.keys()], ["a"])
	assert.deepEqual(advance.skipped.map((row) => row.name), ["b"])
	const full = rules.applyBulk(rows, "advanceFull", 0, { status: "PF Approved" })
	assert.deepEqual(full.changes.get("a"), { advance: 2780 })
	assert.deepEqual(full.changes.get("b"), { advance: 100 })
	const via = rules.applyBulk(rows, "viaCash", 400, { status: "PF Approved" })
	assert.deepEqual([...via.changes.keys()], ["a"])
	const unticked = [baseRow({ name: "c", employee_via_cash: 0 })].map(rules.calculateRow)
	assert.equal(rules.applyBulk(unticked, "viaCash", 100, { status: "PF Approved" }).changes.size, 0)
	assert.equal(rules.applyBulk(rows, "advance", 10, { status: "Draft" }).changes.size, 0)
})

test("bulk bar follows the active chip", () => {
	assert.deepEqual(rules.bulkActionsFor("wages", "canteen", "Draft").actions, ["canteen"])
	for (const view of ["hostel", "migrant", "nonmigrant"]) assert.deepEqual(rules.bulkActionsFor("wages", view, "Draft").actions, ["hostel"])
	assert.deepEqual(rules.bulkActionsFor("wages", "all", "Draft"), { actions: [], hint: "" })
	assert.deepEqual(rules.bulkActionsFor("wages", "canteen", "PF Pending"), { actions: [], hint: "" })
	assert.deepEqual(rules.bulkActionsFor("pf", "all", "PF Pending", { isApprover: true }), { actions: [], hint: "" })
	assert.deepEqual(rules.bulkActionsFor("pf", "all", "PF Pending").actions, [])
	assert.deepEqual(rules.bulkActionsFor("deductions", "hostel", "PF Approved").actions, ["hostel"])
	assert.deepEqual(rules.bulkActionsFor("deductions", "advanceBalance", "PF Approved").actions, ["advance", "advanceFull"])
	assert.deepEqual(rules.bulkActionsFor("deductions", "viaCash", "PF Approved").actions, ["viaCash"])
	assert.deepEqual(rules.bulkActionsFor("deductions", "otherAmount", "PF Approved").actions, ["other"])
	assert.deepEqual(rules.bulkActionsFor("deductions", "all", "PF Approved").actions, [])
})

test("chips count rows; migrant chips list only hostel rows and hide without them", () => {
	const rows = [baseRow({ name: "a", canteen: 1, canteen_amount: 50 }), baseRow({ name: "b", employee: "EMP-2", hostel_amount: 300, issues: "Net pay below 1" })].map(rules.calculateRow).map(withIssues)
	const chips = rules.chipsFor("wages", rows, { editedNames: new Set(["b"]) })
	assert.deepEqual(chips.map((chip) => [chip.key, chip.count]), [["all", 2], ["issues", 1], ["shift", 2], ["piece", 0], ["canteen", 1], ["hostel", 1], ["pf", 2], ["nopf", 0], ["edited", 1]])
	const stay = [baseRow({ name: "m", hostel: 1, is_migrant: 1 }), baseRow({ name: "n", hostel: 1, is_migrant: 0 }), baseRow({ name: "o", hostel: 0, is_migrant: 1 }), baseRow({ name: "p", hostel: 0, is_migrant: 0 })].map(rules.calculateRow).map(withIssues)
	const withMigrant = rules.chipsFor("wages", stay)
	assert.equal(withMigrant.find((chip) => chip.key === "migrant").label, "Migrant + Hostel")
	assert.equal(withMigrant.find((chip) => chip.key === "nonmigrant").label, "Non-migrant + Hostel")
	assert.deepEqual(rules.filterRows(stay, { view: "migrant" }).map((row) => row.name), ["m"])
	assert.deepEqual(rules.filterRows(stay, { view: "nonmigrant" }).map((row) => row.name), ["n"])
	const via = [baseRow({ name: "v", employee_via_cash: 1 }), baseRow({ name: "w", employee_via_cash: 0, via_cash: 50 })].map(rules.calculateRow).map(withIssues)
	assert.deepEqual(rules.filterRows(via, { view: "viaCash" }).map((row) => row.name), ["v"])
	assert.match(rules.fieldError("via_cash", 50, via[1]), /not ticked/)
	assert.equal(rules.fieldError("via_cash", 50, via[0]), "")
	assert.deepEqual(rules.filterRows(rows, { view: "hostel" }).map((row) => row.name), ["b"])
	assert.deepEqual(rules.filterRows(rows, { search: "emp-2" }).map((row) => row.name), ["b"])
	assert.deepEqual(rules.departmentOptions(rows), [{ value: "Cutting", count: 2, label: "Cutting" }])
})

test("totals add up and slip creation settles", () => {
	const rows = [baseRow({ name: "a", advance: 100, advance_balance: 100 }), baseRow({ name: "b", hostel_amount: 300, issues: "x" })].map(rules.calculateRow).map(withIssues)
	const totals = rules.getTotals(rows)
	assert.equal(totals.salary, 6000)
	assert.equal(totals.net, totals.salary + totals.additions - totals.deductions)
	assert.equal(totals.issues, 1)
	assert.equal(totals.hostel, 300)
	assert.ok(!rules.isSlipCreationSettled({ employees: [{ salary_slip: "SS-1" }, { issues: "" }] }))
	assert.ok(rules.isSlipCreationSettled({ employees: [{ salary_slip: "SS-1" }, { issues: "Skipped: already has salary slip SS-2" }] }))
	const draft = { salary_slip: "SS-3", issues: "Salary slip SS-3 left in Draft: Bank Account was not Approved" }
	assert.ok(rules.isSlipLeftInDraft(draft))
	assert.ok(!rules.isSlipFailed(draft))
	assert.ok(!rules.isSlipLeftInDraft({ salary_slip: "SS-1" }))
	assert.ok(rules.isSlipCreationSettled({ employees: [{ salary_slip: "SS-1" }, draft] }))
	assert.ok(!rules.isSlipCreationSettled({ employees: [{ salary_slip: "SS-1" }, { issues: "Bank account not approved" }] }))
})

test("issue rows skipped at submit count as done, not as failed", () => {
	const doc = { skip_issue_rows: 1, employees: [{ salary_slip: "SS-1" }, { issues: "Already has salary slip SS-2 in this period" }] }
	assert.ok(rules.isSlipCreationSettled(doc))
	assert.ok(rules.isSkippedAtSubmit(doc, doc.employees[1]))
	assert.ok(!rules.isSlipFailed(doc.employees[1]))
	assert.ok(!rules.isSkippedAtSubmit({ ...doc, skip_issue_rows: 0 }, doc.employees[1]))
	assert.ok(rules.isSlipFailed({ issues: "Salary slip not created: boom" }))
})


test("selection keeps only rows the current view shows", () => {
	const selected = new Set(["row-1", "row-2"])
	assert.equal(rules.keepShownSelection(selected, [baseRow(), baseRow({ name: "row-2" })]), selected)
	assert.deepEqual([...rules.keepShownSelection(selected, [baseRow({ name: "row-2" })])], ["row-2"])
	assert.equal(rules.keepShownSelection(selected, []).size, 0)
})

test("money keeps paise with a leading minus sign; issue amounts are whole rupees", () => {
	assert.equal(rules.formatMoney(-2000), "−₹2,000")
	assert.equal(rules.formatMoney(150000), "₹1,50,000")
	assert.equal(rules.formatAmount(0), "0")
	assert.deepEqual(rules.previewIssues(rules.calculateRow(baseRow({ advance: 10, advance_balance: 0 }))), ["Advance deduction more than balance 0"])
})

test("deductions show a minus sign except when zero", () => {
	assert.equal(rules.formatDeduction(0), "₹0")
	assert.equal(rules.formatDeduction(0.4), "− ₹0.4")
	assert.equal(rules.formatDeduction(1925), "− ₹1,925")
})

test("columns follow the step and the chip", () => {
	const keys = (layout) => layout.columns.map((item) => item.key)
	const wages = rules.columnsFor("wages", "all", { rows: [baseRow()] })
	assert.deepEqual(keys(wages), ["shift_count", "shift_rate", "shift_amount", "piece_amount", "salary_amount", "canteen", "canteen_amount", "hostel_amount", "pf", "esi", "via_cash", "net_amount"])
	assert.ok(wages.mode && wages.issueColumn && !wages.focused)
	assert.ok(keys(rules.columnsFor("wages", "all", { rows: [baseRow({ welfare_fund: 20 })] })).includes("welfare_fund"))
	assert.deepEqual(keys(rules.columnsFor("pf", "all")), ["shift_rate", "sd_minimum_wages", "shift_count", "payable_days", "ot_shifts", "piece_amount", "salary_amount", "sd_uan", "sd_esic", "pf", "esi", "canteen_amount", "hostel_amount", "net_amount"])
	const deductions = keys(rules.columnsFor("deductions", "all"))
	assert.ok(deductions.includes("pf") && deductions.includes("esi"))
	assert.equal(deductions.at(-1), "net_amount")
	const shift = rules.columnsFor("wages", "shift")
	assert.deepEqual(keys(shift), ["shift_rate", "shift_count", "salary_amount", "net_amount"])
	assert.ok(shift.focused && !shift.mode)
	assert.ok(rules.columnsFor("wages", "issues").issueText)
	const canteen = rules.columnsFor("pf", "all").columns.find((item) => item.key === "canteen_amount")
	assert.equal(rules.columnValue(baseRow({ canteen: 0, canteen_amount: 500 }), canteen), 0)
	assert.equal(rules.columnValue(baseRow({ canteen: 1, canteen_amount: 500 }), canteen), 500)
	assert.deepEqual(keys(rules.columnsFor("pf", "pf")), ["sd_minimum_wages", "shift_count", "payable_days", "ot_shifts", "salary_amount", "pf", "esi", "net_amount"])
	const pfColumns = rules.columnsFor("pf", "all").columns
	const pfShifts = pfColumns.find((item) => item.key === "payable_days")
	const otColumn = pfColumns.find((item) => item.key === "ot_shifts")
	assert.equal(rules.columnValue(baseRow({ shift_count: 8.5, payable_days: 6 }), pfShifts), 6)
	assert.equal(rules.columnValue(baseRow({ shift_count: 8.5, payable_days: 6 }), otColumn), 2.5)
	assert.equal(rules.columnValue(baseRow({ shift_count: 6, payable_days: 6 }), otColumn), 0)
	const minWages = pfColumns.find((item) => item.key === "sd_minimum_wages")
	const row = baseRow()
	assert.equal(rules.columnValue(row, minWages, new Map([[row.employee, { sd_minimum_wages: 444 }]])), 444)
	assert.equal(rules.columnValue(row, minWages, new Map()), 0)
})

test("PF and ESI lock when UAN or ESIC is missing", () => {
	assert.equal(rules.pfLockReason({ sd_uan: "1", sd_esic: "2" }), "")
	assert.equal(rules.pfLockReason(undefined), "")
	assert.equal(rules.pfLockReason({ sd_uan: "1", sd_esic: "" }), "ESIC not set on the Employee, so no PF or ESI")
	assert.equal(rules.pfLockReason({ sd_uan: "", sd_esic: null }), "UAN and ESIC not set on the Employee, so no PF or ESI")
})

test("issues come from server wording and say which fields fix them", () => {
	assert.deepEqual(rules.issueFields("Bank details missing on the Employee: Bank Account No, IFSC Code"), ["bank_ac_no", "ifsc_code"])
	assert.deepEqual(rules.issueFields("Bank account not approved"), ["sd_bank_account_status"])
	assert.deepEqual(rules.issueFields("Staff salary not set on the Employee"), ["sd_staff_salary"])
	assert.deepEqual(rules.issueFields("Advance deduction more than balance 500"), ["advance"])
	assert.deepEqual(rules.issueFields("Already has salary slip SLIP-0001 in this period"), [])
	assert.equal(rules.issueInfo("Already has salary slip SLIP-0001 in this period").type, "Already has salary slip")
	const rows = [{ issueList: ["Bank account not approved", "Advance deduction more than balance 10"] }, { issueList: ["Bank account not approved"] }]
	assert.deepEqual(rules.issueGroups(rows), [["Bank account not approved", 2], ["Advance deduction more than balance", 1]])
	assert.ok(rules.hasIssueType(rows[1], "Bank account not approved"))
})

test("net 0 or less is a row issue fixed by the deductions", () => {
	const info = rules.issueInfo("Net amount is 0 or less")
	assert.equal(info.target, "row")
	assert.deepEqual(rules.issueFields("Net amount is 0 or less"), ["advance", "canteen_amount", "hostel_amount", "other_deductions", "pf", "esi"])
	const negative = rules.calculateRow(baseRow({ other_deductions: 3000, issues: "Net amount is 0 or less" }))
	assert.deepEqual(rules.rowIssues(negative, false), ["Net amount is 0 or less"])
	assert.deepEqual(rules.rowIssues({ ...negative, other_deductions: 0, net_amount: 2780 }, true), [])
	assert.deepEqual(rules.issueGroups([withIssues(negative)]), [["Net amount is 0 or less", 1]])
})

test("field checks match the server rules", () => {
	assert.equal(rules.fieldError("bank_ac_no", "123456789012"), "")
	assert.match(rules.fieldError("bank_ac_no", "12345"), /9 to 18/)
	assert.match(rules.fieldError("bank_ac_no", "1234 5678 90"), /Digits only/)
	assert.match(rules.fieldError("bank_ac_no", "000000000"), /zeros/)
	assert.equal(rules.fieldError("ifsc_code", "sbin0001234"), "")
	assert.match(rules.fieldError("ifsc_code", "SBIN1001234"), /5th/)
	assert.match(rules.fieldError("ifsc_code", "SB1N0001234"), /First 4/)
	assert.match(rules.fieldError("ifsc_code", "SBIN-001234"), /Letters and digits/)
	assert.match(rules.fieldError("sd_staff_salary", 0), /salary/)
	assert.match(rules.fieldError("advance", 600, { advance_balance: 500, net_amount: 5000 }), /balance/)
	assert.match(rules.fieldError("advance", 400, { advance_balance: 500, net_amount: 100, advance: 0 }), /salary/)
	assert.equal(rules.fieldError("advance", 400, { advance_balance: 500, net_amount: 5000 }), "")
})

test("issue views offer the matching bulk fix", () => {
	assert.deepEqual(rules.bulkActionsFor("wages", "issues", "Draft", { isApprover: true, issueType: "Bank account not approved" }).actions, ["approveBank"])
	assert.match(rules.bulkActionsFor("wages", "issues", "Draft", { issueType: "Bank account not approved" }).hint, /HR Manager/)
	assert.deepEqual(rules.bulkActionsFor("deductions", "issues", "PF Approved", { issueType: "Advance deduction more than balance" }).actions, ["advanceToBalance"])
	assert.deepEqual(rules.BULK_APPLIERS.advanceToBalance(baseRow({ advance_balance: 300, advance: 900, net_amount: 100 })), { advance: 300 })
})

test("amounts keep paise instead of rounding to the rupee", () => {
	const server = baseRow({ shift_count: 9.75, shift_rate: 350, shift_amount: 3412.5, salary_amount: 3412.5, piece_amount: 0 })
	assert.equal(rules.mergeRow(server, { shift_count: 4.75 }).salary_amount, 1662.5)
	assert.equal(rules.mergeRow(server, { shift_rate: 510, shift_count: 4.75 }).salary_amount, 2422.5)
	assert.equal(rules.calculateRow(baseRow({ salary_amount: 0.3, pf: 0.1, esi: 0.1, hostel_amount: 0, canteen: 0, advance: 0 })).net_amount, 0.1)
	assert.equal(rules.formatMoney(3412.5), "₹3,412.5")
	assert.equal(rules.formatMoney(3413), "₹3,413")
	assert.equal(rules.formatDeduction(0.004), "₹0")
	assert.equal(rules.toPaise("385.714"), 385.71)
})

test("only HR Manager can submit when the server gives no capability", async () => {
	const { getPayrollAccess } = await import("../src/departments/hr/payroll/usePayrollProcess.js")
	const boot = (roles) => ({ user: { name: "someone@example.com", roles } })
	assert.equal(getPayrollAccess(null, boot(["HR User"])).canSubmit, false)
	assert.equal(getPayrollAccess(null, boot(["HR Manager"])).canSubmit, true)
	assert.equal(getPayrollAccess({ can_submit: false }, boot(["HR Manager"])).canSubmit, false)
})

test("payroll access carries the HR site's desk url from the capability", async () => {
	const { getPayrollAccess } = await import("../src/departments/hr/payroll/usePayrollProcess.js")
	assert.equal(getPayrollAccess({ desk_url: "https://hr.example.com" }, { user: {} }).deskUrl, "https://hr.example.com")
	assert.equal(getPayrollAccess(null, { user: {} }).deskUrl, "")
})

test("the HR site's process is never subscribed or version-checked on this site's socket", async () => {
	const { readFileSync } = await import("node:fs")
	const source = readFileSync(new URL("../src/departments/hr/payroll/usePayrollProcess.js", import.meta.url), "utf8")
	assert.match(source, /useLiveDocument\(\{\s*doctype: PAYROLL_DOCTYPE,\s*name: \(\) => "",/)
})

test("PF lock needs the UAN and ESIC fields to have loaded", () => {
	assert.equal(rules.pfLockReason({ name: "E1", employee_name: "A" }), "")
	assert.equal(rules.pfLockReason(undefined), "")
	assert.match(rules.pfLockReason({ sd_uan: "", sd_esic: "123" }), /UAN not set/)
	assert.equal(rules.pfLockReason({ sd_uan: "1", sd_esic: "2" }), "")
})

test("review totals count only rows that have or will get a slip", () => {
	const rows = [
		{ salary_amount: 1000, net_amount: 900, salary_mode: "Bank", total_deductions: 100, issueList: [] },
		{ salary_amount: 500, net_amount: 500, salary_mode: "Cash", pay_later: 1, total_deductions: 0, issueList: [] },
		{ salary_amount: 700, net_amount: 700, salary_mode: "Cash", total_deductions: 0, issueList: ["Bank account not approved"] },
		{ salary_amount: 300, net_amount: 300, salary_mode: "Cash", total_deductions: 0, salary_slip: "SS-1", issueList: ["Salary slip SS-1 left in Draft: x"] },
	]
	const totals = rules.reviewTotals(rows)
	assert.deepEqual([totals.employees, totals.skipped, totals.salary, totals.net], [3, 1, 1800, 1700])
	assert.deepEqual([totals.bank, totals.cash, totals.payLater], [900, 300, 500])
	assert.equal(totals.bank + totals.cash + totals.payLater, totals.net)
})
