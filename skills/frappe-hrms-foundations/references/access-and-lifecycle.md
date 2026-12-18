# Access, install, employee data, expenses, recruitment, lifecycle: field lessons

Distilled from ~160 Frappe Forum threads (Frappe HR category) and checked against HRMS v17 develop. Thread ids are discuss.frappe.io topic ids.

## Installing and upgrading

- frappe, erpnext and hrms must be on the **same major branch** (`version-NN`). The bench `frappe-dependencies` in hrms `pyproject.toml` pins the matching majors. Mismatches cause errors like `ImportError ... install_fixtures` or `Unknown column 'employment_type'` (100658, 139484).
- **Bench install:**
  ```
  bench get-app --branch version-NN hrms
  bench --site <site> install-app hrms
  bench --site <site> migrate
  bench build --app hrms
  ```
- **Docker:** build a custom image with `apps.json` listing erpnext and hrms on matching branches. An app installed inside a running container disappears on restart (102555, 116770).
- Update all three apps together, then `migrate` and `clear-cache`. Never run `develop` in production.
- **The HR app is hidden** from Website Users and from users without read access on Employee (`check_app_permission`).
- **After a v16 upgrade:**
  - The patch `delete_old_workspaces` removed the old "HR" workspaces.
  - Users whose `default_workspace` was "HR" get "Could not find Default Workspace: HR" when saving an Employee. Clear User `default_workspace` (162479).
  - Sidebars are now Workspace Sidebar records.
- MariaDB is the supported database.

## Permissions and visibility

**`create_user_permission` on Employee**
- It creates User Permissions for both the **Employee and the Company**, and they apply to every role, HR Manager included.
- Ticking it on HR staff's own Employee records makes them see only themselves (44548, 88832). Untick it for HR and payroll users; unticking removes both permissions.
- It defaults off on the Employee form but on in the "Create User" dialog.
- `create_user_automatically` creates the User on insert and needs an email (`prefered_email`, `company_email` or `personal_email`).

**Managers see their team automatically**
- Employee is a nested-set tree on `reports_to`.
- User Permissions expand to descendants unless `hide_descendants = 1`, so a manager's own Employee permission covers everyone below them (107130).
- **Salary leak:** the Employee role has read on Salary Slip, so managers can read reportees' slips. Block it with a `permission_query_conditions` / `has_permission` hook on Salary Slip in a custom app, or a separate User Permission with `hide_descendants = 1` for Salary Slip.

**Employee Self Service user type**
- A restricted desk user type (`apply_user_permission_on = Employee`).
- It auto-creates the Employee User Permission and grants a fixed doctype list: Leave Application, Expense Claim, Employee Advance, Attendance and Shift Requests, Salary Slip (read), Timesheet, and similar.

**Other permission notes**
- Users can hold several role profiles and a module profile.
- **Approval fields** (`status` on Leave Application, `approval_status` on Expense Claim) are permlevel 1. Only HR User, HR Manager and the approver roles can write them. Grant permlevel 1 in Role Permission Manager for other approvers.
- **Missing Submit/Cancel by default:**
  - **Employee Separation:** submit is System Manager only.
  - **Exit Interview:** no role can submit.
  - **Full and Final Statement:** submit is HR Manager only.
  - **Employee Referral:** no role can cancel.
  - Grant these in Role Permission Manager when needed (112205, 87948).
- **Interviewers see all Interviews.** Restrict with `permission_query_conditions` in a custom app (134629).
- "Edit own profile, read others" is not possible with role permissions alone. Use a `has_permission` hook.

## Approver routing

- **Order:**
  1. Employee `leave_approver` / `expense_approver` / `shift_request_approver` (User IDs).
  2. Department approver tables, walking up the department tree.
- Setting a user as approver **on the Employee** auto-assigns the Leave Approver or Expense Approver role. Department approvers do **not** get the role automatically.
- **Workflows (multi-level approval):**
  - Leave Application states must set `status`, and docstatus-1 states must be Approved or Rejected.
  - Expense Claim states must set `approval_status`; Draft blocks submit.
  - Level 1 condition: `doc.leave_approver == frappe.session.user` (or `doc.expense_approver`). Level 2: an `allowed` role.
  - Transition `allow_self_approval` compares with `doc.owner`, not the employee. HR Settings self-approval prevention is **skipped once a Workflow exists**, so block self-approval with a condition such as `frappe.db.get_value('Employee', doc.employee, 'user_id') != frappe.session.user`.
  - The PWA supports workflow actions.

## Employee master and data import

- **Mandatory:** `first_name`, `gender`, `date_of_birth`, `status`, `company`, `date_of_joining`.
- `leave_approver`, `expense_approver`, `shift_request_approver`, `grade`, `default_shift`, `payroll_cost_center` and `employment_type` are HRMS custom fields. Add them through "Select Columns"; they are not in the default import template (165057).
- **Import order:**
  1. Users.
  2. Employees.
  3. A second update pass for `reports_to`, approvers and `user_id`.
- `status = Left` requires `relieving_date`, and fails while active employees still report to that person.
- **Data Import runs on the `default` queue.** "Import never starts" means workers are down (140041).
- **Naming:**
  - `HR Settings.emp_created_by` (Naming Series / Employee Number / Full Name).
  - "Employee Number" makes `employee_number` mandatory. Re-save HR Settings if naming reverts after an update.
  - `employee_name` is always first + middle + last.
- **Rehires and duplicates:** Rename + Merge (Employee allows rename).
- **Promotions and transfers:** record them with Employee Promotion / Employee Transfer so history is kept.

## Expenses and advances

- **Employee Advance:**
  - `advance_account` must be an account of type **Receivable** (Company `default_employee_advance_account`).
  - Flow:
    1. Submit.
    2. Create > Payment (Payment Entry; status becomes Paid).
    3. Create > Expense Claim, which pulls in the advance. Allocation cannot exceed the unclaimed amount or the sanctioned total.
    4. Settle the remainder with Create > Return (Journal Entry), or Create > Deduction from Salary when `repay_unclaimed_amount_from_salary` is set.
- **Expense Claim:**
  - Credits `payable_account` (Company `default_expense_claim_payable_account`) with the Employee as party.
  - Pay it via Payment Entry, or tick `is_paid` with `mode_of_payment`.
  - Expense Claim Type accounts are filled per company from the default expense account.
- Employees and ESS users cannot claim for other employees.
- `HR Settings.enable_multi_currency_expense_claim` allows foreign-currency claims.

## Recruitment

- **Pipeline:**
  1. Staffing Plan (enforced when HR Settings `check_vacancies` is on).
  2. Job Requisition.
  3. Job Opening (`publish`).
  4. Job Applicant.
  5. Interview Round / Interview / Interview Feedback.
  6. Job Offer.
  7. Employee.
- Creating the Employee from a Job Offer marks the Applicant and Offer as Accepted.
- **Public applications:**
  - Turn on System Settings `allow_guests_to_upload_files` for resume uploads (98397).
  - The standard `job_application` web form does not need login.
  - To customise it, build your own web form and set Job Opening `job_application_route`. Do not edit the standard form.
- Job Opening has `prevent_duplicate_applicant`, `publish_applications_received` and `job_opening_template`.
- Interview reminders (`send_interview_reminder`) go to the interviewers **and the applicant**.

## Onboarding, separation, performance

- **Onboarding and Separation templates** create a Project with Tasks.
  - The Project is named `Employee Separation : <employee>` or `Employee Onboarding : <applicant or name>`. A second separation for the same employee fails with "Project Name must be unique" until the old Project is renamed (159773).
  - An Employee Onboarding must be submitted before the Employee is created from it.
- **Full and Final Statement:** settles payables, receivables and assets at exit.
- **No clearance or compliance doctype.** Use separation activities or a custom doctype.
- **Appraisals:**
  1. KRAs.
  2. Appraisal Template, linked to the Designation or set per row.
  3. Appraisal Cycle: `kra_evaluation_method` (Automated Based on Goal Progress or Manual Rating), optional `final_score_formula`, filters, Get Employees, Create Appraisals (queued above 30).
  - The cycle cannot complete while appraisals are still draft.
  - There is no bulk goal creation; use Data Import.

## Customisation and notifications

- **Customize Form:** In List View, Hidden, `depends_on` (`eval:doc.employment_type=='Intern'`).
  - A field cannot change from Data or Select to Link; recreate it.
  - Standard mandatory fields cannot be made optional.
- **Ship customisations** as fixtures (Custom Field, Property Setter) in a custom app so they survive migrate and can be reproduced.
- **HRMS overrides** the Employee, Payment Entry, Timesheet and Project classes. For another override, "last installed app wins".
- **Notifications:**
  - Use a Notification with "Days Before" on `contract_end_date` for contract-end reminders.
  - Birthday and anniversary reminders go to Active employees only.
  - Email links use `host_name` in site_config.
