# Core DocType Field Reference

Field names as stored in the database (use these in Data Import headers, REST payloads and formulas). `*` marks mandatory fields. Values in `[...]` are Link targets or Select options. Verified against HRMS v17 (develop).

## Employee (ERPNext, extended by HRMS)
- Identity: `first_name*`, `middle_name`, `last_name`, `gender*`, `date_of_birth*`, `salutation`, `status*` [Active/Inactive/Suspended/Left], `employee_number`, `naming_series`
- Company: `company*`, `date_of_joining*`, `department`, `designation`, `branch`, `reports_to` [Employee], `grade` [Employee Grade], `employment_type` [Employment Type]
- Contact and user: `cell_number`, `company_email`, `personal_email`, `prefered_contact_email`, `user_id` [User], `create_user_permission`, `create_user_automatically`
- Attendance: `attendance_device_id` (biometric ID), `default_shift` [Shift Type]
- Approvers (User IDs): `leave_approver`, `expense_approver`, `shift_request_approver`
- Salary: `ctc`, `salary_currency`, `salary_mode` [Bank/Cash/Cheque], `bank_name`, `bank_ac_no`, `iban`, `payroll_cost_center`, `employee_advance_account`
- Exit: `resignation_letter_date`, `relieving_date`, `reason_for_leaving`, `notice_number_of_days`, `date_of_retirement`
- Note: `holiday_list` still exists on Employee but holiday lists are resolved through Holiday List Assignment.

## Holiday List Assignment (submittable)
`applicable_for*` [Employee/Company], `assigned_to*` (Dynamic Link), `holiday_list*`, `from_date*`. Employee-level assignment overrides the company-level one from its `from_date`.

## HR Settings (single)
`emp_created_by` [Naming Series/Employee Number/Full Name], `retirement_age`, `standard_working_hours`, `leave_approver_mandatory_in_leave_application`, `expense_approver_mandatory_in_expense_claim`, `restrict_backdated_leave_application`, `role_allowed_to_create_backdated_leave_application`, `prevent_self_leave_approval`, `prevent_self_expense_approval`, `show_leaves_of_all_department_members_in_calendar`, `auto_leave_encashment`, `send_birthday_reminders`, `send_work_anniversary_reminders`, `send_holiday_reminders`, `frequency` [Weekly/Monthly], `send_interview_reminder`, `send_interview_feedback_reminder`, `check_vacancies`, `exit_questionnaire_web_form`, `allow_multiple_shift_assignments`, `allow_employee_checkin_from_mobile_app`, `allow_geolocation_tracking`, `enable_multi_currency_expense_claim`, `unlink_payment_on_cancellation_of_employee_advance`

Leave emails are no longer HR Settings fields (v16+). They are three standard Notification records (Leave Application Pending Approval, Leave Application Status Update, Leave Application Cancelled) sharing the Email Template "Leave Application Notification". Enable, disable or edit those records instead.

## Payroll Settings (single)
`payroll_based_on` [Leave/Attendance], `consider_unmarked_attendance_as` [Present/Absent], `include_holidays_in_total_working_days`, `consider_marked_attendance_on_holidays`, `daily_wages_fraction_for_half_day` (default 0.5), `max_working_hours_against_timesheet`, `disable_rounded_total`, `email_salary_slip_to_employee`, `encrypt_salary_slips_in_emails`, `password_policy`, `email_template`, `show_leave_balances_in_salary_slip`, `process_payroll_accounting_entry_based_on_employee`, `create_overtime_slip`, `mandatory_benefit_application`

## Leave Type
`leave_type_name*`, `max_leaves_allowed`, `applicable_after` (working days after joining), `max_continuous_days_allowed`, `is_carry_forward`, `maximum_carry_forwarded_leaves`, `expire_carry_forwarded_leaves_after_days`, `is_lwp`, `is_ppl`, `fraction_of_daily_salary_per_leave`, `is_optional_leave`, `is_compensatory`, `allow_negative`, `allow_over_allocation`, `include_holiday`, `allow_encashment`, `max_encashable_leaves`, `non_encashable_leaves`, `earning_component` [Salary Component], `is_earned_leave`, `earned_leave_frequency` [Monthly/Quarterly/Half-Yearly/Yearly], `allocate_on_day` [First Day/Last Day/Date of Joining], `rounding` [0.25/0.5/1.0]

## Leave Period
`from_date*`, `to_date*`, `company*`, `is_active`, `optional_holiday_list`

## Leave Policy Assignment (submittable)
`employee*`, `leave_policy*`, `assignment_based_on` [Leave Period/Joining Date], `leave_period`, `effective_from*`, `effective_to*`, `carry_forward`

## Shift Type
`start_time*`, `end_time*`, `holiday_list`, `determine_check_in_and_check_out` [Alternating entries as IN and OUT during the same shift/Strictly based on Log Type in Employee Checkin], `working_hours_calculation_based_on` [First Check-in and Last Check-out/Every Valid Check-in and Check-out], `begin_check_in_before_shift_start_time` (min, default 60), `allow_check_out_after_shift_end_time` (min, default 60), `late_entry_grace_period`, `early_exit_grace_period`, `enable_late_entry_marking`, `enable_early_exit_marking`, `working_hours_threshold_for_half_day`, `working_hours_threshold_for_absent`, `enable_auto_attendance`, `process_attendance_after`, `last_sync_of_checkin`, `auto_update_last_sync`, `mark_auto_attendance_on_holidays`, `absent_buffer_days`, `allow_overtime`, `overtime_type`

## Shift Schedule (submittable)
`shift_type*`, `frequency*` [Every Week/Every 2 Weeks/Every 3 Weeks/Every 4 Weeks], `repeat_on_days*` (weekday rows). Assign to employees with Shift Schedule Assignment.

## Salary Component
`salary_component*`, `salary_component_abbr*`, `type*` [Earning/Deduction/Employer Contribution], `accounts` (company + account rows), `depends_on_payment_days` (default 1), `is_tax_applicable` (default 1), `is_income_tax_component`, `variable_based_on_taxable_salary`, `exempted_from_income_tax`, `deduct_full_tax_on_selected_payroll_date`, `statistical_component`, `do_not_include_in_total`, `do_not_include_in_accounts`, `remove_if_zero_valued` (default 1), `round_to_the_nearest_integer`, `is_flexible_benefit`, `max_benefit_amount`, `condition`, `amount_based_on_formula`, `formula`, `amount`, `arrear_component`, `accrual_component`, `payout_method`, `disabled`

## Salary Structure (submittable, named by prompt)
`company*`, `currency*`, `is_active*` [Yes/No], `payroll_frequency` [Monthly/Fortnightly/Bimonthly/Weekly/Daily], `earnings`, `deductions`, `employer_contributions` (Salary Detail rows: `salary_component`, `abbr`, `amount`, `amount_based_on_formula`, `formula`, `condition`, `depends_on_payment_days`, `statistical_component`, ...), `salary_slip_based_on_timesheet`, `salary_component` + `hour_rate` (timesheet pay), `leave_encashment_amount_per_day`, `max_benefits`, `mode_of_payment`, `payment_account`

## Salary Structure Assignment (submittable)
`employee*`, `salary_structure*`, `from_date*`, `company*`, `currency*`, `base`, `variable`, `ctc`, `income_tax_slab`, `payroll_payable_account`, `payroll_cost_centers` (cost center + percentage rows), `taxable_earnings_till_date`, `tax_deducted_till_date`, `leave_encashment_amount_per_day`, `max_benefits`

## Payroll Period
`company*`, `start_date*`, `end_date*`

## Income Tax Slab (submittable)
`effective_from*`, `currency*`, `company`, `slabs*` (from_amount, to_amount, percent_deduction, condition), `standard_tax_exemption_amount`, `allow_tax_exemption`, `tax_relief_limit`, `other_taxes_and_charges`

## Payroll Entry (submittable)
`company*`, `posting_date*`, `payroll_frequency`, `start_date*`, `end_date*`, `currency*`, `exchange_rate*`, `payroll_payable_account*`, `cost_center*`, `payment_account`, `bank_account`, filters (`branch`, `department`, `designation`, `grade`), `validate_attendance`, `salary_slip_based_on_timesheet`, `deduct_tax_for_unsubmitted_tax_exemption_proof`, `employees` (rows), `status` [Draft/Submitted/Cancelled/Queued/Failed], `error_message`

## Company (HR & Payroll tab added by HRMS)
`default_payroll_payable_account`, `default_expense_claim_payable_account`, `default_employee_advance_account`

## Department (fields added by HRMS)
`payroll_cost_center`, `leave_block_list`, `leave_approvers`, `expense_approvers`, `shift_request_approver` (approver tables of User IDs)

## Designation (fields added by HRMS)
`appraisal_template`, `skills`
