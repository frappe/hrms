---
name: frappe-hrms-foundations
description: Core knowledge for implementing Frappe HR (the `hrms` app) for a company. Covers what Frappe HR is, how it sits on Frappe Framework and ERPNext, the module map, roles, the end-to-end implementation sequence (company setup, org structure, employees, leave, attendance and shifts, payroll, expenses, recruitment, performance, separation, go-live), and the pitfalls that break real rollouts. Load this first whenever the task involves setting up, configuring, migrating data into, or troubleshooting a Frappe HR / HRMS site, before any module-specific skill.
---

# Frappe HR Foundations

You are implementing Frappe HR for a real organisation. Your job is to translate the customer's HR policies into configuration (masters, settings, rules, formulas) so that day-to-day HR runs inside the system without code changes. Treat it the way an experienced implementation consultant would: understand the policy first, configure in dependency order, verify with a test employee, then roll out.

## 1. What Frappe HR is

- **Frappe HR** (app name `hrms`, repo `github.com/frappe/hrms`) is an open-source (GPLv3) HR and Payroll application by Frappe Technologies.
- It is built on **Frappe Framework** (Python + MariaDB/Postgres + JS, metadata-driven) and **requires ERPNext** (`required_apps = ["frappe/erpnext"]`). Several core masters live in ERPNext, not HRMS.
- It covers the full employee lifecycle: recruitment, onboarding, employee records, shifts, attendance, leave, expenses and advances, payroll, income tax, benefits, performance, training, transfers and promotions, separation and full-and-final settlement.
- Payroll and expenses post accounting entries into ERPNext's General Ledger, so HR and finance share one chart of accounts.
- Two user interfaces:
  - **Desk** (`/desk`, HR app home is `/desk/hr-setup`): the admin/back-office UI used by HR, payroll and managers.
  - **Employee PWA** (`/hrms`): a mobile-first self-service app for employees (check-in/out, leave applications, expense claims, advances, salary slips, approvals). It can be installed on phones.
- Regional logic in core is thin: India tax exemptions and HRA (`hrms/regional/india`) and UAE gratuity. Indian statutory payroll (PF, ESI, PT, LWF) ships as the separate `india_payroll` app. Other countries are handled through configuration (components, formulas, tax slabs). Check `bench --site <site> list-apps` before assuming a statutory feature is missing.
- Version rule: frappe, erpnext and hrms must be on the same major branch (`version-NN`) and are updated together. Never run `develop` in production.

## 1a. Reference files (load when working on that area)

| File | Load when |
|---|---|
| `references/doctype-reference.md` | You need exact field names for imports, API payloads or formulas |
| `references/payroll.md` | Salary components, formulas, payment days, tax, Payroll Entry, accounting, one-offs |
| `references/leave.md` | Holiday lists, leave types, allocations, earned leave, carry forward, opening balances, approvals |
| `references/attendance.md` | Shifts, auto attendance, overtime, PWA check-in, geofencing |
| Skill `frappe-hrms-biometric-attendance` | Any biometric device work: choosing an integration path, the sync tool, custom push integrations, troubleshooting check-ins and auto attendance |
| `references/access-and-lifecycle.md` | Install/upgrade, permissions, approver routing, workflows, employee import, expenses, recruitment, onboarding, separation, appraisals |

The reference files are distilled from ~520 Frappe Forum threads and checked against the v17 code. They hold the symptom, cause and fix detail for the problems real implementers hit most often.

## 2. Where things live (ERPNext vs HRMS)

| Owned by ERPNext (setup / accounts) | Owned by HRMS |
|---|---|
| Company, Fiscal Year, Chart of Accounts, Cost Center | HR Settings, Payroll Settings |
| Employee (HRMS adds fields: approvers, grade, default shift, payroll cost center, employment type) | Employee Grade, Employment Type |
| Department (HRMS adds approvers, payroll cost center, leave block list) | Leave, Attendance, Shift doctypes |
| Designation (HRMS adds appraisal template, skills) | Salary Component / Structure / Slip, Payroll Entry |
| Branch, Holiday List | Holiday List Assignment |
| Mode of Payment, Bank Account, Journal Entry | Expense Claim, Employee Advance, Gratuity |
| User, Role, Role Profile, User Permission (Frappe) | Recruitment, Appraisal, Training, Separation doctypes |

HRMS adds a **HR & Payroll** tab on Company with `default_payroll_payable_account`, `default_expense_claim_payable_account`, and `default_employee_advance_account`. Set these before running payroll or expenses.

## 3. Frappe Framework concepts you must understand

- **DocType**: a table plus form plus permissions defined as metadata. Every record is a *document*.
- **Link field**: foreign key to another DocType by `name`. A link must point to an existing record, which drives the order you create masters in.
- **Child table**: rows stored in a separate DocType but edited inside a parent (e.g. Salary Structure earnings rows, Leave Policy details).
- **Single DocType**: one-record settings doctype (HR Settings, Payroll Settings).
- **Submittable documents**: have `docstatus` 0 (Draft), 1 (Submitted), 2 (Cancelled). Only submitted documents take effect (an unsubmitted Salary Structure Assignment does nothing). Submitted documents cannot be edited; you **cancel** and **amend** (creates `NAME-1`). Never delete submitted documents to "fix" data.
- **Naming**: naming series (e.g. `HR-EMP-`), field-based (Leave Type, Salary Component use their own name), or prompt.
- **Roles and permissions**: Role-based DocType permissions plus **User Permissions** that restrict a user to specific records (an Employee user restricted to their own Employee record).
- **Workflows**: optional multi-step approval states on top of docstatus. Leave Application and Expense Claim already have built-in approval via `status` / `approval_status` and approver fields; add a Workflow only when the customer needs extra levels. With a Workflow: docstatus 1 states must set `status` to Approved or Rejected (Expense Claim: `approval_status`), and HR Settings `prevent_self_leave_approval` / `prevent_self_expense_approval` stop being enforced, so block self-approval with a transition condition.
- **Permlevel**: some fields (leave `status`, expense `approval_status`, check-in `time`) are permission level 1 and writable only by specific roles.
- **Customization without forking**: Custom Field, Property Setter (Customize Form), Client Script, Server Script, Print Format, Notification, Email Template, Workspace. Never edit files inside `apps/hrms` or `apps/erpnext` for a customer configuration; those are overwritten on update.
- **Scheduler**: background jobs that HR depends on (see section 9). If the scheduler is disabled, earned leave, auto attendance and expiry will silently not happen.
- **Data Import**: built-in CSV/XLSX importer (insert or update), respects validations and naming. Preferred for bulk masters and employees.

## 4. Module map

| Module (workspace) | Key DocTypes | Purpose |
|---|---|---|
| HR Setup | HR Settings, Employee Grade, Employment Type, Holiday List Assignment, Identification Document Type | Global configuration |
| Tenure (lifecycle) | Employee Onboarding (+Template), Employee Promotion, Employee Transfer, Employee Separation (+Template), Exit Interview, Full and Final Statement, Employee Grievance | Joining to exit |
| Recruitment | Staffing Plan, Job Requisition, Job Opening, Job Applicant, Interview Round/Type, Interview, Interview Feedback, Job Offer, Appointment Letter, Employee Referral | Hiring pipeline |
| Shift and Attendance | Shift Type, Shift Assignment, Shift Schedule, Shift Schedule Assignment, Shift Request, Shift Location, Employee Checkin, Attendance, Attendance Request, Employee Attendance Tool, Overtime Type, Overtime Slip | Time and presence |
| Leaves | Leave Type, Leave Period, Leave Policy, Leave Policy Assignment, Leave Allocation, Leave Application, Leave Adjustment, Compensatory Leave Request, Leave Encashment, Leave Block List, Leave Control Panel, Leave Ledger Entry | Leave entitlement and usage |
| Expenses | Expense Claim Type, Expense Claim, Employee Advance, Travel Request, Vehicle Log | Reimbursements |
| Performance | Appraisal Cycle, Appraisal Template, KRA, Goal, Appraisal, Employee Performance Feedback, Employee Feedback Criteria | Reviews and goals |
| Payroll | Salary Component, Salary Structure, Salary Structure Assignment, Bulk Salary Structure Assignment, Payroll Period, Payroll Entry, Salary Slip, Additional Salary, Employee Incentive, Retention Bonus, Salary Withholding, Arrear, Payroll Correction, Payroll Settings | Pay calculation and posting |
| Tax and Benefits | Income Tax Slab, Employee Tax Exemption Category / Sub Category / Declaration / Proof Submission, Employee Other Income, Employee Benefit Application / Claim, Gratuity Rule, Gratuity | Tax and benefits |
| Training | Training Program, Training Event, Training Feedback, Training Result, Skill, Employee Skill Map | Learning |

See `references/doctype-reference.md` for the important fields of the core setup doctypes.

## 5. Roles

| Role | Typical holder | Can do |
|---|---|---|
| System Manager | Implementer / IT admin | Everything, including settings and customization |
| HR Manager | Head of HR | Full HR and payroll masters, settings, submit payroll |
| HR User | HR executives | Day-to-day HR transactions, most masters |
| Leave Approver | Managers | Approve leave applications assigned to them |
| Expense Approver | Managers / finance | Approve expense claims assigned to them |
| Interviewer | Panel members | View interviews and submit feedback |
| Employee | Every staff user | Self-service on their own records |
| Employee Self Service (User Type) | Staff who only need self-service | Restricted desk user type with a fixed doctype list (leave, expense, advance, attendance and shift requests, salary slip read, timesheet) and an automatic User Permission on their Employee |

A default Role Profile **HR** bundles HR User, HR Manager, Leave Approver, Expense Approver.

Approver routing: Employee `leave_approver` / `expense_approver` / `shift_request_approver` (User IDs) first, then the Department approver tables up the tree. Only the **first** department approver is defaulted and notified. Setting an approver on the Employee auto-assigns the approver role; Department approvers do not get it automatically. The chosen approver gets a document share with submit rights, but any user with the approver role who can read the document can approve it; restrict with a Workflow condition if needed.

Default permissions with gaps: Employee Separation submit is System Manager only, Exit Interview has no submitter, Full and Final Statement submit is HR Manager only, Employee Referral has no cancel. Grant these in Role Permission Manager when the process needs them.

Payroll is sensitive: decide with the customer who can see salary data. Note that the Employee role can read Salary Slip and managers inherit visibility over their `reports_to` subtree, so managers can read reportees' slips unless you restrict Salary Slip (see `references/access-and-lifecycle.md`).

## 6. Implementation sequence

Configure strictly in this order. Each step depends on Link targets created in earlier steps.

### Phase 0: Discovery (do this before touching the system)
Collect the policy decisions in section 10. Write them down as the configuration spec and confirm with the customer. Most implementation failures are policy ambiguity, not software bugs.

### Phase 1: Foundation
1. **Company** (with country, default currency, chart of accounts) and **Fiscal Year**. Usually done in the ERPNext setup wizard.
2. **Accounts and Cost Centers** needed by HR: Salary Payable (payroll payable), salary expense accounts per component, statutory liability accounts (PF, tax, insurance), Expense Claim Payable, Employee Advances (asset), bank/cash account. Set the Company HR & Payroll tab defaults.
3. **Holiday List(s)** covering the full year: weekly offs plus public holidays. Create one per location or work-week pattern.
4. **Holiday List Assignment** (submittable): assign a holiday list to the **Company** (default for everyone) and to individual **Employees** who differ, each with a `from_date` inside the holiday list's own date range. Since v16 HRMS resolves holiday lists only through these assignments; `Company.default_holiday_list` and `Employee.holiday_list` still exist but are ignored. An employee-level assignment wins indefinitely over the company one, so every year add new assignments for employees with overrides (the v16 migration created such overrides from old `Employee.holiday_list` values). Missing assignments cause "No Holiday List was found" errors in leave, attendance and payroll.
5. **HR Settings**: employee naming (`emp_created_by`: Naming Series / Employee Number / Full Name), retirement age, approver mandatory flags, backdated leave restrictions, self-approval prevention, reminders, check-in from mobile and geolocation, multi-currency expense claims.
6. **Payroll Settings**: `payroll_based_on` (Leave or Attendance), `consider_unmarked_attendance_as`, `include_holidays_in_total_working_days`, `daily_wages_fraction_for_half_day`, rounding, salary slip emailing and encryption, `process_payroll_accounting_entry_based_on_employee`.

### Phase 2: Organisation structure
7. **Branch** (locations), **Department** (tree, per company; set leave/expense/shift approvers and payroll cost center here when they are department-wide), **Designation**, **Employee Grade** (can carry a default salary structure), **Employment Type** (Full-time, Part-time, Probation, Contract, Intern, etc. are pre-created).

### Phase 3: Employees
8. Import **Employees** with Data Import. Minimum mandatory: `first_name`, `gender`, `date_of_birth`, `date_of_joining`, `company`, `status`. Strongly recommended: `department`, `designation`, `branch`, `grade`, `employment_type`, `reports_to`, `company_email` / `personal_email`, `attendance_device_id` (unique), bank details, `payroll_cost_center`. The HRMS fields (approvers, `grade`, `default_shift`, `payroll_cost_center`, `employment_type`) are custom fields: add them via "Select Columns", they are not in the default template. Data Import runs on background workers; if it never starts, workers are down.
9. Import in passes: Users first, then Employees, then an update pass for `reports_to`, approvers and `user_id`.
10. Link `user_id` for employees who need self-service (or use `create_user_automatically`, which needs an email). Tick `create_user_permission` for ordinary staff so they only see their own records. **Never tick it on HR, payroll or admin users' own Employee records**: it restricts them to their own Employee and Company for every role, so an HR Manager suddenly sees one employee. Managers see their `reports_to` subtree automatically.
11. Set approvers (`leave_approver`, `expense_approver`, `shift_request_approver`) as **User IDs**, not employee IDs.
12. Employees who have already left: import with `status = Left` and `relieving_date` only if history is required (fails while active employees still report to them); otherwise exclude them.

### Phase 4: Leave
13. **Leave Types**: one per entitlement (Casual, Sick, Privilege/Earned, Leave Without Pay, Compensatory, Optional). Key flags: `is_lwp` (deducts pay), `is_ppl` with `fraction_of_daily_salary_per_leave` (partially paid), `is_earned_leave` with `earned_leave_frequency`, `rounding` and `allocate_on_day` (accrues by scheduler), `is_carry_forward` with `maximum_carry_forwarded_leaves` and `expire_carry_forwarded_leaves_after_days`, `allow_encashment` with `max_encashable_leaves` / `non_encashable_leaves`, `include_holiday` (sandwich rule within one application), `allow_negative`, `allow_over_allocation`, `applicable_after` (calendar days after joining, checked only when applying), `max_continuous_days_allowed`, `max_leaves_allowed` (caps the total including carry forward), `is_optional_leave`, `is_compensatory`. **The seeded leave types all ship with `include_holiday = 1`**; untick it unless holidays inside leave should count.
14. **Leave Period** for the leave year (per company), marked `is_active`, optionally with an optional-holiday list. An active period is required for comp-off, optional leave and Leave Control Panel.
15. **Leave Policy** (submittable): `annual_allocation` per leave type. Put **all** leave types in one policy: an employee can have only one Leave Policy Assignment per period.
16. **Leave Policy Assignment** (submittable, bulk via list view or Leave Control Panel). `assignment_based_on = Leave Period` pro-rates mid-period joiners; `Joining Date` grants a full year from the joining date with no pro-rata. Submitting creates Leave Allocations. **Earned leave only accrues on allocations created this way**, never on manual Leave Allocations or Leave Control Panel plain allocations.
17. **Opening balances** at go-live: either a back-dated Leave Allocation for the pre-go-live period plus a go-live assignment with `carry_forward = 1`, or Leave Adjustment (one per allocation) on the generated allocation. `unused_leaves` is computed and cannot be imported. Details and limits in `references/leave.md`. Do not back-create historical leave applications unless the customer insists.
18. Leave balances are computed from the **Leave Ledger Entry** table (allocations, applications, encashments, expiries). Never edit ledger rows directly; fix the source document. Attendance marked On Leave does not consume balance; only a Leave Application does.

### Phase 5: Shifts and attendance
19. **Shift Type**: start/end time (start after end means a night shift crossing midnight), the check-in window (`begin_check_in_before_shift_start_time`, `allow_check_out_after_shift_end_time`, default 60 min each; logs outside it become off-shift), grace periods with `enable_late_entry_marking` / `enable_early_exit_marking`, half-day and absent thresholds (by working hours), `determine_check_in_and_check_out`, `working_hours_calculation_based_on`, `holiday_list` (overrides the employee's), `enable_auto_attendance` with `process_attendance_after`, `auto_update_last_sync`, `absent_buffer_days`, `allow_overtime` with `overtime_type`.
20. Assign shifts: `default_shift` on Employee for the common case, **Shift Assignment** for date ranges (Shift Assignment Tool, Roster UI at `/hr/roster`), **Shift Schedule** + **Shift Schedule Assignment** for rotating rosters (auto-creates assignments hourly), **Shift Request** for employee-initiated changes. Do not mix `default_shift` with assigned rosters for the same employee.
21. **Employee Checkin** sources: PWA/mobile (optionally with geolocation and a Shift Location geofence set on the Shift Assignment), or biometric devices via `POST /api/method/hrms.hr.doctype.employee_checkin.employee_checkin.add_log_based_on_employee_field` matched on `attendance_device_id` (the `frappe/biometric-attendance-sync-tool` does this; set its `ERPNEXT_VERSION` to 14 or higher). With `allow_geolocation_tracking` on, every check-in, biometric included, needs real latitude and longitude. Recipes in `references/attendance.md`.
22. Auto attendance runs per shift type in the `hourly_long` queue and marks Present / Half Day / Absent; On Leave comes from approved leave. It only processes shifts that ended before `last_sync_of_checkin`: tick `auto_update_last_sync` for PWA, manual or single-device setups, or let the device sync tool push it. Manual alternatives: Employee Attendance Tool, Attendance Request (can also correct an existing record), Upload Attendance.
23. If `payroll_based_on = Attendance`, attendance must be complete and submitted for the whole period before payroll, and `consider_unmarked_attendance_as` decides how gaps are paid.

### Phase 6: Payroll
24. **Payroll Period** (financial year for tax projection) per company.
25. **Income Tax Slab** (submittable) with `effective_from`, slabs, optional conditions, `standard_tax_exemption_amount`, `allow_tax_exemption`, other taxes and charges. Needed only where income tax is computed in payroll.
26. **Salary Components**: type Earning / Deduction / Employer Contribution, a unique `salary_component_abbr` (used in formulas), an account **for every company** (a missing account makes slips fail silently during payroll), and behaviour flags: `depends_on_payment_days` (prorate for LWP/joining/relieving), `is_tax_applicable`, `is_income_tax_component`, `variable_based_on_taxable_salary` (the tax deduction itself; it must have no amount or formula), `statistical_component` (computed but not paid, used as an intermediate value), `do_not_include_in_total`, `remove_if_zero_valued`, `round_to_the_nearest_integer`, `is_flexible_benefit`, `arrear_component`, `accrual_component` with `payout_method`. These flags are copied onto structure rows on every save, so change them on the component.
27. **Salary Structure** (submittable, per company and currency, with `payroll_frequency`): earnings, deductions and employer contribution rows, each with a fixed `amount` or `amount_based_on_formula` + `formula`, plus an optional `condition`.
28. **Salary Structure Assignment** (submittable) per employee: `salary_structure`, `from_date`, `base`, `variable`, `income_tax_slab` (mandatory wherever tax is computed), `payroll_payable_account`, `payroll_cost_centers`. For mid-year go-live set `taxable_earnings_till_date` and `tax_deducted_till_date` so tax projection is correct. Use **Bulk Salary Structure Assignment** for many employees. A salary revision is a new assignment with a later `from_date`, never an edit of the old one. One assignment applies to a whole slip period, so start revisions on a period start date or use **Arrear** for the difference.
29. Run payroll with **Payroll Entry**: choose company, frequency, period, filters (branch, department, designation, grade), payroll payable account, cost center and payment account; Get Employees, Create Salary Slips, review, Submit Salary Slips (posts the accrual Journal Entry), then Make Bank Entry (payment Journal Entry).
    - Get Employees only finds employees whose submitted assignment has the **same** payroll payable account, currency and frequency as the Payroll Entry.
    - The payroll payable account must have `account_type = Payable`.
    - A Salary Slip submitted on its own, outside Payroll Entry, posts no accounting entry.
    - Slips with errors or negative net pay stay draft silently; check the status message.
    - Runs over 30 employees are queued (`status` Queued / Failed with `error_message`), so background workers must be running.
30. One-off pay items go through **Additional Salary** (bonus, deduction, arrears for a specific payroll date), **Employee Incentive**, **Retention Bonus**. Hold pay with **Salary Withholding**. Corrections after submission go through **Payroll Correction** or **Arrear** rather than cancelling closed months.

#### Salary formula rules
- Formulas and conditions are **single Python expressions** evaluated in a sandbox: no `if`/`elif` statements, no `&&`, no chained ranges. Bands use `a if x <= 10000 else b if x <= 15000 else 0`, or one row per band with its own Condition.
- Available names: component **abbreviations** (evaluated top to bottom; a row below is pre-seeded as 0, so a wrong order silently gives 0, not an error), Salary Structure Assignment fields (`base`, `variable`), all Employee fields including custom ones (`grade`, `branch`, `date_of_joining`), and Salary Slip fields (`payment_days`, `total_working_days`, `leave_without_pay`, `start_date`, `end_date`, `gross_pay` in deductions). `employee` is the ID string, so write `date_of_joining`, not `employee.date_of_joining`. `ctc` resolves to `Employee.ctc`.
- Allowed functions: `int`, `float`, `round`, `rounded`, `min`, `max`, `ceil`, `floor`, `date`, `getdate`, `get_first_day`, `get_last_day`. No `date_diff`, `abs`, `sum` or `len`; dunder access is blocked.
- Compare strings with quotes: `grade == "G1"`.
- Examples: `base * 0.5` (Basic, DPD on), `B * 0.4` (HRA from Basic abbr `B`), `min(B * 0.12, 1800)` (capped contribution, DPD off since `B` is already prorated), condition `branch == "Mumbai"`, condition `payment_days > 0`.
- Payment days dependency (DPD): on for base earnings, off for rows derived from an already prorated abbreviation (the structure refuses to save otherwise). Keep DPD off on formulas that read period values like `start_date`, and test them on a draft slip.
- Use statistical components for intermediate values (e.g. gross for statutory ceilings) so they are not paid out.
- Values typed on a slip revert on save; use Additional Salary instead.
- Always preview with a test employee: on the Salary Structure use "Preview Salary Slip", or create a draft Salary Slip and check each row before running a full Payroll Entry. Many more patterns in `references/payroll.md`.

### Phase 7: Expenses and advances
31. **Expense Claim Types** (Travel, Food, Medical, Calls, Others are pre-created) with default account per company.
32. Approval: `expense_approver` on Employee or Department; HR Settings controls whether approver is mandatory and whether self-approval is blocked.
33. **Employee Advance**: the advance account must be of type **Receivable**. Submit, pay via Payment Entry, then pull it into an Expense Claim; return the remainder via Journal Entry or recover it through payroll with `repay_unclaimed_amount_from_salary` (Create > Deduction from Salary). Expense Claim posts to Expense Claim Payable with the employee as party and is paid via Payment Entry or `is_paid` with a mode of payment.

### Phase 8: Other modules (configure only if in scope)
- **Recruitment**: Staffing Plan, Job Requisition, Job Opening (can be published on the website job portal), Job Applicant, Interview Rounds with interviewers and skill-based feedback, Job Offer with Job Offer Term Template, Appointment Letter Template. HR Settings `check_vacancies` enforces staffing plans. For public applications with resume upload, turn on System Settings `allow_guests_to_upload_files`; for a custom form, build a new web form and set Job Opening `job_application_route` instead of editing the standard one.
- **Onboarding / Separation**: templates with activities (tasks assigned to users/roles), Exit Interview with questionnaire web form, Full and Final Statement for settlement (payables, receivables, assets). Each boarding document creates a Project named after the employee, so a second separation for the same employee fails until the old Project is renamed. Submit an Employee Onboarding before creating the Employee from it.
- **Performance**: KRAs, Appraisal Template (KRAs + weightage + rating criteria), link template to Designation, Appraisal Cycle to generate appraisals in bulk, Goals, 360 feedback via Employee Performance Feedback.
- **Promotion / Transfer**: use Employee Promotion and Employee Transfer so the change is recorded in employee history instead of editing the Employee directly.
- **Gratuity**: Gratuity Rule with slabs, applicable components; UAE has a standard rule set.

### Phase 9: Go-live
34. Validate with 3 to 5 representative employees (new joiner, mid-month leaver, LWP case, high earner for tax, different branch) before bulk runs.
35. Run at least one **parallel payroll** against the customer's previous system and reconcile net pay per employee to the rupee/cent.
36. Enable the scheduler, confirm email accounts (HR Settings / Payroll Settings sender), and confirm employees can log in to `/hrms`.
37. Hand over: who submits payroll, who approves leave, how to revise salaries, how to onboard and offboard.

## 7. How to act on a site

Prefer, in this order:
1. **Desk UI / Data Import** for anything the customer will repeat themselves later (so the process is reproducible).
2. **REST API**: `GET/POST/PUT /api/resource/<DocType>[/<name>]`, `POST /api/method/<dotted.path>` for whitelisted methods; authenticate with API key/secret (`Authorization: token key:secret`). To submit, insert then set `docstatus` to 1 (or call `frappe.client.submit`).
3. **bench**: `bench --site <site> console` (`frappe.get_doc({...}).insert()`, `.submit()`, then `frappe.db.commit()`), `bench --site <site> execute <dotted.path>`, `bench --site <site> migrate` after app updates.

Rules:
- Work on a staging or test site first; never experiment on production data.
- Do not bypass validations (`ignore_permissions`, `ignore_mandatory`, direct SQL) to make data go in; the validation is usually telling you a setup step is missing.
- Respect submit semantics: cancel and amend, never delete or edit submitted docs via SQL.
- Dates drive almost everything (assignments, periods, allocations). Check `from_date` / `effective_from` before concluding a record is "not working".
- Keep customer-specific logic in Custom Fields, Property Setters, Server/Client Scripts or a separate custom app, never in `hrms` or `erpnext` source. Export customisations as fixtures so they survive migrate and can be reproduced. Client Scripts do not run for documents created in bulk (Payroll Entry slips, imports); use Server Scripts or doc_events for logic that must always apply.
- Many HR operations depend on background workers (payroll runs, Data Import, appraisal creation, auto attendance in the long queue). Check that workers and the scheduler are running before debugging "nothing happens".
- Record every configuration decision so the implementation can be reproduced on another site.

## 8. Common pitfalls (ranked by how often they show up on the forum)

| Symptom | Usual cause | Fix |
|---|---|---|
| Weekends/holidays counted inside leave | Seeded leave types have `include_holiday = 1` | Untick it on the Leave Type |
| "No Holiday List was found" or the old year's list used | Missing Holiday List Assignment, or an employee-level assignment overriding the new company one | Add/cancel assignments; `from_date` inside the list's range |
| Earned leave not accruing, or full year credited on day one | Allocation not created by a Leave Policy Assignment, or scheduler/long worker down on the accrual date (missed days are not retried) | Use a policy assignment; monitor the scheduler |
| Auto attendance does nothing | `last_sync_of_checkin` stale, `process_attendance_after` too late, check-ins off-shift or flagged `skip_auto_attendance`, long-queue worker down | `auto_update_last_sync`, Fetch Shifts, untick the skip flag, check workers |
| Biometric push 404 or "No Employee found" | Sync tool on `ERPNEXT_VERSION = 13`, GET instead of POST, device user ID not equal to `attendance_device_id` | See `references/attendance.md` |
| Salary formula SyntaxError or wrong band | if/elif, `&&`, chained ranges, unquoted strings | Single conditional expression or one row per band |
| Component silently 0 | References an abbreviation evaluated later, or condition false | Reorder rows; test on a draft slip |
| Mid-month joiner/leaver paid in full, or PF prorated twice | `depends_on_payment_days` set wrongly | DPD on for base earnings, off for derived rows |
| Get Employees finds nobody | Assignment's payroll payable account, currency or frequency differs from the Payroll Entry | Align them; payable account must be type Payable |
| Some slips stay draft after Submit | Component without an account for the company, or negative net pay | Read the Payroll Entry status message; fix and resubmit |
| Slip submitted but no accounting entry | Slip submitted outside Payroll Entry | Always run through Payroll Entry |
| Tax looks wrong or errors | No Payroll Period, no `income_tax_slab` on the assignment, slab `from_amount` not previous `to_amount + 1`, missing YTD figures for mid-year go-live | See `references/payroll.md` |
| Edits on a salary slip revert | Slip is recalculated on save | Additional Salary |
| HR Manager sees only their own record | `create_user_permission` ticked on their Employee | Untick it (removes the Employee and Company User Permissions) |
| Employees see each other's data | No User Permission on Employee for that user | Tick `create_user_permission` for staff |
| Approver cannot change status / no Submit button | Permlevel 1 field or missing DocPerm (Separation, Exit Interview, F&F) | Role Permission Manager |
| Self-approval allowed despite HR Settings | A Workflow exists on the doctype | Transition condition blocking the employee's own user |
| Data Import or payroll stuck in Queued | Background workers not running | Start workers; check RQ |
| "Unknown column" / ImportError after update | frappe, erpnext, hrms on different majors | Same `version-NN` branch, then migrate |
| "Could not find Default Workspace: HR" after v16 | User `default_workspace` points to a deleted workspace | Clear it on the User |

Known bugs in v17 develop, found by reading the code (not reproduced on a site):
- Leave allocations created by Leave Policy Assignment get no `leave_period` (`leave_policy_assignment.py` checks `assignment_based_on == "Leave Policy"`, a value that never occurs), so `auto_leave_encashment` likely fails for them.
- For rows with payment-days dependency, the full-cycle amount comes from the assignment's evaluation, so formulas reading period values can use the wrong context.

## 9. Background jobs HR depends on

| Frequency | Job |
|---|---|
| Hourly (long) | Auto attendance for all shift types, update last sync of checkins, auto shift creation from Shift Schedule Assignments |
| Daily | Birthday and work anniversary reminders, interview feedback reminders, expire shift assignments, close expired job openings |
| Daily (long) | Expire leave allocations / carry-forward, generate leave encashment (only if HR Settings `auto_leave_encashment`), allocate earned leaves (no catch-up for missed days) |
| Weekly / Monthly | Holiday reminders in advance |
| Every few minutes | Interview reminders |

Check with `bench --site <site> scheduler status` and enable with `bench --site <site> enable-scheduler`.

## 10. Discovery checklist (policy questions to answer before configuring)

**Organisation**: legal entities (one Company each), locations, departments, designations, grades, employment types, reporting lines, who approves what.

**Calendar**: work week per location, public holidays, optional/restricted holidays, leave year (calendar or financial), payroll year.

**Leave**: leave types, annual quota, accrual (upfront or monthly earned, credit on first day, last day or joining day), pro-rating for joiners, probation eligibility, tenure-based increases (needs one policy per band), carry forward limits and expiry, encashment rules, sandwich rule (holidays inside leave), half days, negative balance, compensatory off, backdated applications, approval levels.

**Attendance**: how time is captured (biometric, mobile, manual), number of devices and their punch codes (drives the last-sync strategy), geofence radius per location, shifts and rotations, night shifts, grace periods, late marks policy (no built-in pay penalty), half-day and absent thresholds, overtime rules with multipliers and caps, whether payroll is based on attendance or leave, push notifications on self-hosted sites.

**Payroll**: pay frequency, pay date, salary structure per grade/role, every earning and deduction with its formula and cap, statutory contributions (employee and employer), income tax method, LWP deduction method (calendar days vs working days), joining/leaving proration, arrears, bonuses, loans and advances recovery, payment mode and bank, payroll accounting (cost center per department/project), payslip format and delivery.

**Expenses**: claim categories, limits, approval chain, advances, reimbursement through payroll or separately, multi-currency.

**Data migration**: employee master, opening leave balances, year-to-date taxable earnings and tax deducted, current salary structures, open advances and loans, historical data needed or not.

**People and access**: who are HR managers, HR users, approvers, payroll processors; whether all employees get self-service logins; data visibility restrictions for salary.
