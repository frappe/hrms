# Attendance, shifts, check-ins and the PWA: field lessons

Distilled from ~100 Frappe Forum threads (Frappe HR category) and checked against HRMS v17 develop. Thread ids are discuss.frappe.io topic ids.

## How auto attendance works

`ShiftType.process_auto_attendance` runs per shift type in the `hourly_long` scheduler queue. A missing long-queue worker stops it while the manual "Mark Attendance" button still works (149162).

It does nothing unless the Shift Type has all three of:
- `enable_auto_attendance`
- `process_attendance_after`
- `last_sync_of_checkin`

It processes Employee Checkins that meet all of these:
- `shift` is this shift type
- `offshift = 0`
- `skip_auto_attendance = 0`
- no linked `attendance`
- `time >= process_attendance_after`
- the shift's actual end is before `last_sync_of_checkin`

**`last_sync_of_checkin` means "every log before this time has arrived".**
- **PWA, manual entry or a single device:** tick `auto_update_last_sync`. The hourly job then sets it to the shift's actual end plus one minute. The Server Script workarounds in old threads are obsolete.
- **Several devices that sync with lag:** leave `auto_update_last_sync` off and let the sync tool push it.

**Absent marking:**
- Absent is marked for days from `max(process_attendance_after, date_of_joining)` up to the last shift before `last_sync_of_checkin`, minus `absent_buffer_days` (default 1).
- `absent_buffer_days = 0` is allowed only with `auto_update_last_sync`.
- Absent is marked only for employees with an active Shift Assignment, or with this shift as `default_shift`.

**Statuses:**
- Auto attendance marks Present, Half Day or Absent.
- On Leave comes from approved leave.
- Thresholds: `working_hours_threshold_for_half_day` and `working_hours_threshold_for_absent` (0 disables) apply to hours computed per `working_hours_calculation_based_on`. Both are halved on half holidays.
- `mark_auto_attendance_on_holidays` marks attendance on holidays when check-ins exist.

**Silent skip:** if attendance creation throws (duplicate, overlapping shift, inactive employee), the logs get `skip_auto_attendance = 1` and a comment "Reason for skipping auto attendance". They are never retried until someone unticks the flag.

## Shift window and off-shift logs

- **Shift window:** `[start_time - begin_check_in_before_shift_start_time, end_time + allow_check_out_after_shift_end_time]`, default 60 minutes each side.
- **Logs outside the window:**
  - Get `offshift = 1` and no shift.
  - After fixing shifts or margins, run the Employee Checkin list action **Fetch Shifts** (131894, 162467).
- **Night shifts:**
  - `start_time > end_time` means the shift crosses midnight.
  - The attendance date is the shift start date.
  - Shift length plus both margins must stay under 24 hours.
- **Timezone:** a wrong system timezone shifts every log (142822).
- **Fixes after attendance exists:**
  - Cancel the Attendance (this unlinks its check-ins; the next run re-marks it), or use an Attendance Request.
  - A linked check-in's `time` cannot be edited.
  - Shift Type `start_time` cannot change while unlinked logs exist.
- **Duplicate checks:**
  - Duplicates are checked per shift.
  - A `default_shift` (day) plus an assigned non-overlapping night shift can give two attendances on one date, and double payment days under attendance-based payroll (146767).
  - Do not rely on `default_shift` for employees rostered through assignments.
  - Keep `allow_multiple_shift_assignments` off unless it is needed.

## Shift assignment options

- **`default_shift` on Employee:** for the common case.
- **Shift Assignment:** date ranges. Bulk via **Shift Assignment Tool**, or the Roster UI at `/hr/roster`.
- **Shift Schedule + Shift Schedule Assignment (rotations):**
  - Shift Schedule: one `shift_type`, `frequency` Every 1 to 4 Weeks, `repeat_on_days`.
  - Shift Schedule Assignment: `employee`, `create_shifts_after`, `shift_status`, `shift_location`.
  - `process_auto_shift_creation` (hourly) creates assignments about 90 days ahead.
  - A/B rotation: two schedules on "Every 2 Weeks" with staggered start dates.
  - Alternate Saturdays off: separate Holiday Lists, or Shift Type `holiday_list` (58756).
- **Shift Request:** employee requests, approved by `shift_request_approver`.

## Late entry, early exit, overtime

- **Late entry / early exit:**
  - Settings: `enable_late_entry_marking` + `late_entry_grace_period`, and `enable_early_exit_marking` + `early_exit_grace_period`. A grace of 0 flags any lateness.
  - Flags land on Attendance `late_entry` / `early_exit`, and show in the Monthly Attendance Sheet and Shift Attendance reports.
  - There is **no built-in payroll penalty** for late marks; see payroll.md for the Server Script recipe.
- **Overtime:**
  - Shift Type `allow_overtime` + `overtime_type`. Shift Assignment `overtime_type` overrides it.
  - Present attendance gets `actual_overtime_duration` = working hours minus shift length. Breaks are not deducted.
  - Overtime Type fields:
    - `overtime_calculation_method`: Salary Component Based or Fixed Hourly Rate.
    - Standard, weekend and public holiday multipliers.
    - `maximum_overtime_hours_allowed`: per-day cap.
    - `overtime_salary_component`.
  - Overtime Slip (per employee per payroll period) creates Additional Salary on submit.
  - `Payroll Settings.create_overtime_slip` lets Payroll Entry create and submit the slips.

## Biometric devices

Summary only. For full setup, custom integrations and the troubleshooting tree, use the `frappe-hrms-biometric-attendance` skill. Do not use an Employee-role user for integrations: `Employee Checkin.time` is permission level 1 and is silently reset to "now" for that role.

**API**

`POST /api/method/hrms.hr.doctype.employee_checkin.employee_checkin.add_log_based_on_employee_field`

- Auth: header `Authorization: token <api_key>:<api_secret>`.
- Params:
  - `employee_field_value`
  - `timestamp` (`YYYY-MM-DD HH:MM:SS`)
  - `device_id`
  - `log_type` (IN/OUT)
  - `skip_auto_attendance`
  - `employee_fieldname`
  - `latitude`, `longitude`
- **POST only.** GET no longer works.
- `employee_fieldname` must be `name`, `employee` or `attendance_device_id`. Custom lookup fields no longer work.
- The device user ID must equal Employee `attendance_device_id`, which is unique. Otherwise you get "No Employee found".
- The API user needs create on Employee Checkin, read on Employee, and write on Shift Type (to push `last_sync_of_checkin`). The HR User role covers all three.

**frappe/biometric-attendance-sync-tool** (for ZKTeco-style devices)

Config (`local_config.py`):
- `ERPNEXT_API_KEY`, `ERPNEXT_API_SECRET`, `ERPNEXT_URL`.
- **`ERPNEXT_VERSION` of 14 or higher.** The template ships 13, which calls the old `erpnext.hr...` path and gets a 404.
- `PULL_FREQUENCY`, `IMPORT_START_DATE`.
- `devices`: `device_id`, `ip`, `punch_direction`, `clear_from_device_on_fetch`, `latitude`, `longitude`.
- `shift_type_device_mapping`: the tool pushes `last_sync_of_checkin` only after every mapped device has synced.

Device and log-type gotchas:
- `punch_direction: None` leaves `log_type` empty. That works with "Alternating entries as IN and OUT during the same shift", but "Strictly based on Log Type in Employee Checkin" throws "Log Type is required". Use `'AUTO'` with `device_punch_values_IN` / `device_punch_values_OUT`.
- ZKTeco connection failures: set comm key 0.
- Give each device a static IP or a DHCP reservation.

**Geolocation:** once `HR Settings.allow_geolocation_tracking` is on, **every** check-in, biometric included, needs non-zero latitude and longitude. Put real device coordinates in the sync tool config; the template's 0.0 fails.

## PWA (`/hrms`) check-in

- The employee needs `user_id` linked on the Employee and the Employee role. Employee role already has create/read on Employee Checkin.
- If login hangs or the page is blank, run `bench build --app hrms`.
- `allow_employee_checkin_from_mobile_app` only hides the panel; it is not enforced on the server.
- The check-in `time` is permlevel 1. An employee's check-in always uses server time and cannot be backdated.
- **Geofence:**
  - Create a **Shift Location** with `checkin_radius` (metres).
  - Set it as `shift_location` on the Shift Assignment or Shift Schedule Assignment.
  - Outside the radius raises CheckinRadiusExceededError.
  - Employees on `default_shift` only are **not** fenced; give them assignments.
- **Push notifications:**
  - Push Notification Settings `enable_push_notification_relay`, plus `push_relay_server_url` in site_config.
  - Frappe Cloud provides the relay; self-hosted sites need their own.
  - `erpnext_fcm` is deprecated.
- The PWA check-in panel is fixed; custom check-in fields do not show (149395).

## Gaps

- **One Attendance per employee per date per shift.** No hour-level mixed statuses. Use Timesheets for project hours.
- **No IP-based check-in restriction.** Use a before_insert Server Script on `frappe.local.request_ip`.
- **No continuous GPS tracking.**
- **Large check-in tables:** use Report view if the list view is slow (164365).
