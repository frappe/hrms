# Payroll: field lessons

Distilled from ~180 Frappe Forum threads (Frappe HR category) and checked against HRMS v17 develop. Thread ids in brackets are discuss.frappe.io topic ids (`https://discuss.frappe.io/t/<id>`).

## How a salary slip is calculated

1. Salary Structure Assignment (SSA): the latest submitted SSA with `from_date` on or before the slip end date is used for the **whole** period. A mid-month revision applies to the entire month (51061, 57645). Start revisions on a period start date, or use **Arrear** for the difference.
2. Evaluation context, in override order (later wins):
   1. Every component abbreviation, pre-seeded with 0.
   2. Salary Slip field defaults.
   3. SSA fields (`base`, `variable`, ...).
   4. All Employee fields, including `custom_*`.
   5. The slip's own fields (`payment_days`, `total_working_days`, `leave_without_pay`, `absent_days`, `start_date`, `end_date`, `gross_pay`, ...).
3. Rows evaluate top to bottom in one pass: earnings, then deductions, then employer contributions. A reference to a row **below** silently gives 0, not an error, because every abbreviation is pre-seeded with 0 (141053, 38131).
4. Proration: only rows with `depends_on_payment_days` (DPD) are prorated, as `full-cycle amount * payment_days / total_working_days`. `payment_days` already accounts for joining date, relieving date and LWP.
5. Tax rows (`variable_based_on_taxable_salary`) are computed after the structure rows from the Income Tax Slab.

## Formula and condition syntax

- Formulas and conditions are single Python expressions. There is no `if`/`elif` statement, no `&&`, and no chained ranges like `5000 <= base >= 10000`.
- Banded values: `base*0.01 if base <= 10000 else base*0.02 if base <= 15000 else 0`, or one row per band with a simple Condition (57214, 47794, 56121).
- Multi-line formulas are joined with spaces automatically.
- Compare strings with straight quotes: `grade == "G1"`, not `grade == G1` or `grade == 1` (130796).
- Allowed functions: `int`, `float`, `round`, `rounded`, `min`, `max`, `ceil`, `floor`, `date`, `getdate`, `get_first_day`, `get_last_day`. Not available: `date_diff`, `abs`, `sum`, `len`. Lambdas, walrus and dunder access are blocked.
- `employee` is the ID string. Write `date_of_joining` directly, not `employee.date_of_joining` (161546).
- `ctc` in a formula resolves to `Employee.ctc`, not the SSA's computed CTC.
- `gross_pay` is reliable only in deduction rows.

## Patterns that work

| Need | Formula / condition |
|---|---|
| Basic as % of base | `base * 0.5` (DPD on) |
| Allowance from Basic | `B * 0.4` (DPD off if `B` is already prorated, otherwise it prorates twice) |
| Capped contribution | `min(B * 0.12, 1800)` (DPD off) |
| Floor on a levy | `max(0.0275 * gross_pay, 300)` |
| Month-only allowance | `5000 if getdate(start_date).month == 6 else 0` (DPD off, see bug note) |
| Tenure condition | `(getdate(end_date) - getdate(date_of_joining)).days > 60` |
| By grade / branch / type | condition `grade == "G1"`, `branch != "Main"`, `employment_type == "Intern"` |
| Skip on full LOP | condition `payment_days > 0` |
| Round up | `ceil(gross_pay * 0.0075)` or tick `round_to_the_nearest_integer` on the component |
| Custom field present | `bool(custom_pf_account)` |

Country notes from threads:
- **Kenya** (149926): NSSF `min(0.06*base, 3000)`, SHIF `max(0.0275*gross_pay, 300)`, Housing Levy `0.015*gross_pay`. Personal relief is a credit. `tax_relief_limit` on Income Tax Slab is an income threshold, not a credit, so compute PAYE as a formula deduction such as `max(0, <band formula> - 2400)`.
- **Nigeria PAYE** (39987): consolidated relief through statistical components, then a band formula.
- **30-day month rule** (Gulf, Egypt; 74937, 157568): there is no setting for it.
  - Use DPD off with `base - base/30*(total_working_days - payment_days)`.
  - Turn `include_holidays_in_total_working_days` on.
  - Daily rate is `base/30`.
- **India**: statutory PF, ESI, PT and LWF ship in the separate `india_payroll` app, not in core HRMS.

## Payment days

- `Payroll Settings.payroll_based_on`:
  - **Leave**: only approved leave of an `is_lwp` (or `is_ppl`) leave type reduces pay. Absent attendance is ignored.
  - **Attendance**: Absent, Half Day and LWP reduce pay, and unmarked days follow `consider_unmarked_attendance_as`.
- `include_holidays_in_total_working_days`: the divisor is calendar days (on) or working days (off).
- **DPD rules:**
  - DPD on for base earnings (Basic, HRA).
  - DPD off for rows derived from an already prorated abbreviation (PF on Basic).
  - Saving a structure throws a "Payment Days Dependency" error if a DPD formula row references a DPD abbreviation.
- DPD, `is_tax_applicable`, `variable_based_on_taxable_salary` and `is_flexible_benefit` are copied from the **Salary Component** onto the structure row on every save. Change these flags on the component.
- **Possible bug (v17 develop, from reading the code, not tested):** for a DPD row the full-cycle amount comes from the SSA's evaluation, not the slip period's (`salary_slip.py` `add_structure_component`). A DPD formula that reads period values (`start_date`, `leave_without_pay`, custom slip fields) may use the wrong context. Keep DPD off on such rows and prorate inside the formula, and test with a draft slip.

## Income tax

- **Prerequisites:**
  - A Payroll Period covering the slip, otherwise "Start and end dates not in a valid Payroll Period".
  - `income_tax_slab` set on every SSA. Bulk-imported SSAs often miss it (150928).
  - Slab `effective_from` on or before the payroll period start.
- Slabs are annual and marginal. Enter percentages only, with `from_amount` equal to the previous `to_amount + 1`.
- **Projection:** monthly tax = (projected annual tax minus tax already deducted) / remaining periods. Tax therefore varies month to month (60571).
- The tax component must have no amount or formula.
- Cess and surcharges go in `Income Tax Slab.other_taxes_and_charges`. A formula row referencing the tax abbreviation gets 0, because tax is computed after the structure rows.
- **Mid-year go-live:** set `taxable_earnings_till_date` and `tax_deducted_till_date` on the SSA.
- Non-calendar cycles (26th to 25th): Payroll Period boundaries must match the slip boundaries or the projection is off (109734, 160541).
- Payroll Entry `deduct_tax_for_unsubmitted_tax_exemption_proof` uses only submitted Proofs, not Declarations.

## Payroll Entry and accounting

- Get Employees returns only employees whose submitted SSA matches the Payroll Entry on all of these (32008, 20776, 70175):
  - same `payroll_payable_account`
  - same currency
  - same `payroll_frequency` (or the same timesheet flag)
  - status not Inactive
  - joined on or before the end date
  - not relieved before the start date
- The payroll payable account must have `account_type = Payable`. Older forum advice to leave it blank is wrong now.
- **GL posting:**
  - Submitting slips through Payroll Entry ("Submit Salary Slip") posts the accrual Journal Entry.
  - "Make Bank Entry" posts the payment.
  - A Salary Slip submitted on its own posts **no GL entry**.
- Slips with negative net pay or a validation error, usually a Salary Component missing an account for the company (85143), stay draft silently and are listed in the Payroll Entry status message.
- Employer contributions (type Employer Contribution, `employer_contributions` table) show on the slip, are excluded from net pay, and get their own JV.
- `Payroll Settings.process_payroll_accounting_entry_based_on_employee` posts party-wise lines.
- Runs over 30 employees are queued: background workers and redis must be running. Status Queued/Failed, see `error_message`.
- Salary slip email goes to Employee `prefered_email`. The PDF renders during submit.

## Manual changes and one-offs

- Values typed on a slip revert on save because the structure is re-evaluated (30157, 152018). Use instead:
  - **Additional Salary**: one-off or `is_recurring` with from/to dates. Set `overwrite_salary_structure_amount` to replace the row, and `deduct_full_tax_on_selected_payroll_date` for bonuses.
  - A structure row with amount 0 and no formula; a value typed on the slip then survives.
- Other one-offs:
  - **Employee Incentive**, **Retention Bonus**.
  - **Salary Withholding** to hold pay.
  - **Payroll Correction** to reverse LWP of a past month.
  - **Arrear** to recompute past slips after a backdated revision (components flagged `arrear_component`).
- **Late-day deductions:**
  1. Add a custom Int field on Salary Slip.
  2. Fill it in a Server Script on Salary Slip, event **Before Validate** (Before Save runs after the calculation), by counting Attendance with `late_entry=1` in the period.
  3. Use it in a DPD-off formula.
  - Client scripts never run for slips created by Payroll Entry (95653).
- **Timesheet pay:**
  - Salary Structure: `salary_slip_based_on_timesheet`, `salary_component`, `hour_rate`.
  - Payroll Entry: tick "Salary Slip Based on Timesheet".
  - Submitted Timesheets in the period are pulled in.
- **Overtime:** Overtime Type plus Shift Type `allow_overtime` produce an Overtime Slip, which becomes Additional Salary. `Payroll Settings.create_overtime_slip` creates slips from Payroll Entry (see attendance.md).
- Employee Advance recovery: `repay_unclaimed_amount_from_salary`, then Create > Deduction from Salary.
- Accruals such as vacation pay: Salary Component `accrual_component` with `payout_method`.

## Gaps

- **Only one slip per employee per period.** An incentive after payroll closes goes to the next period's Additional Salary, or JE plus Payment Entry (164869).
- **No split pay modes** (part bank, part cash). Leave the bank blank and pay from Payroll Payable with several Payment Entries (164784).
- **Loans** live in the separate `lending` app (Salary Slip Loan integration).
- **Payroll Entry methods are document methods.** Customise them with `override_doctype_class` in a custom app, not `override_whitelisted_methods` (141293).
- **YTD and MTD fields** (`year_to_date`, `month_to_date`, component `year_to_date`) exist on the slip for print formats.
