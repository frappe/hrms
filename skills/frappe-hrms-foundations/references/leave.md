# Leave and holidays: field lessons

Distilled from ~85 Frappe Forum threads (Frappe HR category) and checked against HRMS v17 develop. Thread ids are discuss.frappe.io topic ids.

## Holiday lists (v16+)

- HRMS resolves holiday lists **only** from submitted **Holiday List Assignment** records (`hrms.utils.holiday_list.get_holiday_list_for_employee`). `Company.default_holiday_list` and `Employee.holiday_list` still exist in ERPNext but HRMS ignores them.
- **Precedence:**
  - The latest employee-level assignment on or before the date wins, and stays in effect indefinitely.
  - The company assignment only covers dates before the employee's first assignment.
- **v16 migration:**
  - The patch `create_holiday_list_assignments` turned every old `Employee.holiday_list` into an employee-level assignment.
  - Those pin employees to last year's list even after a new company assignment exists (159233).
  - Each year, add new assignments for employees with overrides, or cancel the overrides.
- An assignment's `from_date` must fall inside the holiday list's own date range.
- Shift Type `holiday_list` overrides the employee's for attendance purposes.

## Leave Type flags that bite

- **All five seeded leave types ship with `include_holiday = 1`** (Casual, Compensatory Off, Sick, Privilege, Leave Without Pay). This is the most common "weekends counted as leave" cause (31521, 19063, 139749). Untick it unless the sandwich rule is the policy.
- `include_holiday` counts holidays inside **one** application's range only. Leave on Friday plus a separate application on Monday does not deduct the weekend. Cross-application sandwich rules need a Server Script.
- `applicable_after` is in calendar days from joining and is checked only on Leave Application. The allocation is still created.
- `max_leaves_allowed` caps the **total** allocation, carry-forward included, and silently trims carry-forward.
- `allow_over_allocation` is needed when an allocation exceeds the number of days in its period (large opening balances).
- `allow_negative` skips the allocation-period check and turns "insufficient balance" into a warning.
- `max_continuous_days_allowed` chains the same leave type only. There is no rule against clubbing different types.

## Allocation mechanics

- **One Leave Policy Assignment (LPA) per employee per period.** Overlapping LPAs are rejected whatever the policy, so put every leave type in one Leave Policy (135563).
- `assignment_based_on`:
  - **Leave Period** pro-rates when `date_of_joining` is after the period start (non-earned types rounded to whole days).
  - **Joining Date** sets the window to DOJ through 12 months later and grants a **full** year with no pro-rata.
- Probation-specific entitlement needs its LPA to end at confirmation, because LPAs cannot overlap.
- Leave balance is computed from **Leave Ledger Entry** rows (allocations, applications, encashments, expiries). Never edit ledger rows; fix the source document.
- Attendance marked "On Leave" does **not** consume balance (91597). Only a Leave Application does.

## Earned leave

- Accrual runs in `hrms.hr.utils.allocate_earned_leaves` (`daily_long`). It only processes allocations created by an LPA whose Leave Type has `is_earned_leave = 1`.
- A manual Leave Allocation, or Leave Control Panel with `allocate_based_on_leave_policy = 0`, never accrues. Typing 18 into `new_leaves_allocated` grants all 18 on day one (64691, 58936).
- Set `annual_allocation` in the Leave Policy row.
- Per-period amount is annual / frequency, then `rounding` (blank, 0.25, 0.5, 1.0). Annual 24 monthly gives 2 (139910).
- `allocate_on_day`: First Day, Last Day (default), Date of Joining (monthly only).
- A backdated LPA credits the periods that have already passed, and the allocation gets an **Earned Leave Schedule** table.
- **Missed run days are not retried.** If the scheduler was down on an `allocation_date`, that row is never attempted. "Retry Failed Allocations" handles only rows that were attempted and failed. Monitor the scheduler.
- New allocations of earned leave from an LPA cannot be edited after submit. Use Leave Adjustment.

## Carry forward and expiry

- Carry forward happens only if:
  - the Leave Type has `is_carry_forward`, **and**
  - the next allocation has `carry_forward = 1` (LPA "Add unused leaves from previous allocations", the allocation itself, or Leave Control Panel `carry_forward`).
- Otherwise `process_expired_allocation` (`daily_long`) expires the balance at `to_date` (65182, 138439).
- `maximum_carry_forwarded_leaves` caps the carried amount. `expire_carry_forwarded_leaves_after_days` expires only the carried portion.
- Carry-forward compounds; there is no FIFO aging ("expire after 3 years").
- Backdated allocations, applications or cancellations before a carry-forward allocation are blocked (BackDatedAllocationError).

## Opening balances at go-live

`unused_leaves` is computed from the previous allocation's ledger, so an imported value is overwritten.

Choose one of:

**Option A (carry-forward chain)**
1. Create a back-dated Leave Allocation for the pre-go-live period with the balance as `new_leaves_allocated`.
   - Set `allow_over_allocation` if it exceeds the days in that period.
   - Keep `max_leaves_allowed` blank or high enough.
2. Submit the go-live LPA with `carry_forward = 1`, keeping `maximum_carry_forwarded_leaves` and the expiry days in mind.

**Option B (adjustment)**
1. Submit the LPA.
2. On the generated allocation, use Actions > Adjust Allocation, which creates a **Leave Adjustment** (Allocate or Reduce).
- Only one submitted adjustment is allowed per allocation; amend it to change it.
- Allocate is capped by `max_leaves_allowed`. Reduce cannot exceed the current balance.
- A negative opening balance needs `allow_negative` plus a back-dated Leave Application.

Opening allocations must not overlap the LPA allocation for the same leave type (OverlapError).

## Applications and approval

- "Application period cannot be outside leave allocation period" or "Insufficient leave balance": there is no submitted allocation covering both dates. An application that spans two allocations must be split at the boundary (139116).
- `status` (Open/Approved/Rejected/Cancelled) is permlevel 1. The approver sets it, then submits. Submitting with status Open throws.
- Half day: `half_day` + `half_day_date`, deducts 0.5, cannot fall on a holiday. It is blocked if a submitted Present attendance already exists for that date; cancel the attendance first (140543).
- On approval, attendance is created as On Leave or Half Day, skipping holidays when `include_holiday = 0`.
- **Approver default:**
  - `Employee.leave_approver` if set.
  - Otherwise the **first row only** of the Department `leave_approvers` table. Only that user is notified (145727).
  - The dropdown also lists approvers up the department tree.
- The selected approver gets a document share with submit rights. **Any** Leave Approver who can read the document can approve it. To restrict approval to the assigned approver, use a Workflow condition `frappe.session.user == doc.leave_approver`.
- **Workflows:**
  - States with docstatus 1 must set `status` to Approved or Rejected.
  - Cancelling needs a docstatus 2 state.
  - Once a Workflow exists, `HR Settings.prevent_self_leave_approval` is skipped. Block self-approval with a transition condition instead.
- `restrict_backdated_leave_application` + `role_allowed_to_create_backdated_leave_application` control backdating.
- **Leave Block List** (company, departments, dates, allowed users) blocks approval on those dates.

## Other leave features

- **Compensatory off** (39472, 20624):
  - Leave Type `is_compensatory`; the policy allocates 0.
  - Compensatory Leave Request requires:
    - every worked day to be a holiday in the employee's list;
    - a submitted Present, Work From Home or Half Day attendance on each of those days;
    - an active Leave Period on the day after the work ends.
  - There is no comp-off expiry window and no comp-off for overtime on working days.
- **Optional holidays:** Leave Type `is_optional_leave`, plus `Leave Period.optional_holiday_list` on an **active** Leave Period. Applied dates must be in that list. Allocate the quota through the policy.
- **Encashment:**
  - Leave Type: `allow_encashment`, `earning_component`, `max_encashable_leaves`, `non_encashable_leaves`.
  - The rate comes from the SSA `leave_encashment_amount_per_day`, falling back to the Salary Structure.
  - Submitting creates Additional Salary, or GL entries with `pay_via_payment_entry`.
  - `HR Settings.auto_leave_encashment` creates drafts after an allocation ends (`generate_leave_encashment`, `daily_long`).
  - **Known bug (v17 develop):** `leave_policy_assignment.py` sets `leave_period` on generated allocations only when `assignment_based_on == "Leave Policy"`, a value that never occurs. So LPA allocations have no `leave_period`, and auto-encashment (Leave Encashment `leave_period` is mandatory) likely fails for them. Test before relying on auto-encashment, or create encashments manually.
- **Leave Control Panel:**
  - `dates_based_on`: Leave Period, Joining Date or Custom Range.
  - `allocate_based_on_leave_policy = 1` creates LPAs; 0 creates plain allocations that never accrue.
  - It lists only employees with no existing allocation of those types in the range.
  - Failures go to Error Log.
- **No tenure-based step-up** of entitlement. Use one policy per tenure band and pick it at each year's LPA.
