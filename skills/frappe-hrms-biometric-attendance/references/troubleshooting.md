# Biometric attendance troubleshooting tree

Work top-down: confirm each stage of the pipeline before looking at the next.

Run the Python snippets in `bench --site <site> console`. Run the SQL in `bench --site <site> mariadb`. Read only, unless a step says to fix. Never edit submitted Attendance or linked check-ins with SQL; cancel through the UI or API instead.

Error strings below are quoted verbatim from HRMS v17.

## A. No check-ins arrive

**1. Is anything arriving from this device?**

```python
frappe.get_all("Employee Checkin", filters={"device_id": "HO_ENTRY"},
    fields=["name", "employee", "time", "creation", "log_type"], order_by="creation desc", limit=10)
```

If rows exist but are old, the stream has stopped; go on to step 2.

**2. On the sync host, read `LOGS_DIRECTORY/error.log` and `logs.log`.**

| Log text | Cause | Fix |
|---|---|---|
| `Device fetch failed.` with `ZKNetworkError: timed out` or `can't reach device (ping ...)` | Wrong IP, different subnet, firewall on TCP 4370, ICMP blocked, device on push-only firmware | `ping <ip>`, `nc -zv <ip> 4370`; fix the IP reservation; patch `ommit_ping=True`; switch to the BioTime API path |
| `ZKErrorResponse: Unauthenticated` | Comm Key set on the device | Set Comm Key 0, or pass `password=` in `ZK(...)` |
| `Broken pipe`, `broken ACK` | Another program holds the device, flaky link, huge log buffer | Close vendor software, try `force_udp=True`, longer timeout |
| Years like 2034 or 2080, `__decode_time` ValueError | Device clock wrong, or not fully ZK compatible | Fix the clock / firmware, or use vendor software or the API |
| `API Call to ERPNext Failed.` | Any non-allowlisted server error | Read `attendance_failed_log_<id>.log` for the code and message, then use the table below |
| `Device Attendance Dump Found in Log Directory` | Previous run crashed after fetching; the tool retries the dump first | Fix the underlying error; delete the dump only after confirming its logs are in HRMS |
| KeyError `latitude` / `longitude` | Config written by the GUI or an old template | Add the keys to every device |
| `requests.exceptions.SSLError` | Broken or self-signed certificate on the site | Fix the certificate |
| Nothing at all in the logs | Tool not running, cron without `cd`, Windows service in System32 with a relative `LOGS_DIRECTORY` | Run under systemd / Task Scheduler with an absolute path |

**3. Server responses** (in `attendance_failed_log_<id>.log` or the HTTP response):

| Response | Cause | Fix |
|---|---|---|
| 404, or "has no attribute" for `erpnext.hr...` | `ERPNEXT_VERSION` <= 13 on v14+ | Set it to the real major (15, 16, 17) |
| 401 / `validate_api_key_secret` | Wrong key or secret, keys regenerated, `ERPNEXT_URL` includes the method path, or a proxy strips `Authorization` | Regenerate keys; base URL only; test `GET /api/method/frappe.auth.get_logged_user` |
| 403 / PermissionError | API user lacks create on Employee Checkin or write on Shift Type | Give the HR User role |
| 417 `Log Type is required for check-ins falling in the shift: X.` | Shift is "Strictly based on Log Type" and the punch has no log type | Use `punch_direction: 'AUTO'` (check the device's punch codes) or switch the shift to Alternating |
| 417 `Latitude and longitude values are required for checking in.` | HR Settings `allow_geolocation_tracking` is on and the device sends 0.0 | Real coordinates per device, or turn tracking off |
| 417 `You must be within {0} meters of your shift location to check in.` | Shift Assignment has a `shift_location` with a radius and the device coordinates are outside it | Correct device coordinates or the radius |
| 417 `No Employee found for the given employee field value. 'attendance_device_id': X` | See C | |
| 417 `This employee already has a log with the same timestamp.` | Re-push after clearing logs or `status.json`, or two tools on one device | Harmless when allowlisted (code 3); run one tool per device |
| 405 / method not allowed | Custom script calling with GET | Use POST |
| 500 | Server exception | Read the Error Log on the site |

Allowlisted errors are matched on English text. If the API user's language is not English, they halt the batch instead of being skipped.

**4. Check `status.json`.**
- `<id>_push_timestamp` null means the last push did not complete.
- `<id>_pull_timestamp` should advance every run.

## B. Check-ins arrive but `time` is wrong (all equal to the sync time)

```python
frappe.get_roles("<api user>")
```

If the user has only the Employee role, the permission-level-1 `time` field is reset to "Now" on insert. Give the user HR User; existing rows need their attendance cancelled and their time corrected.

If the times are off by a fixed number of hours, see I.

## C. "No Employee found"

```sql
SELECT name, employee_name, attendance_device_id, status FROM tabEmployee WHERE attendance_device_id = '<device user id>';
```

Also read the codes logged in `attendance_failed_log_<id>.log` (code 417 with this message).

Fixes:
- Set `attendance_device_id` exactly, including leading zeros and vendor prefixes.
- If a custom integration passes the Employee ID, send `employee_fieldname = "name"`.
- Inactive employees are rejected by design ("Transactions cannot be created for an Inactive Employee").

## D. Check-ins have no shift or are off-shift

```python
frappe.get_all("Employee Checkin", filters={"offshift": 1}, fields=["name", "employee", "time"], limit=20)

from hrms.hr.doctype.shift_assignment.shift_assignment import get_actual_start_end_datetime_of_shift
get_actual_start_end_datetime_of_shift("<employee>", frappe.utils.get_datetime("2026-10-15 09:02:00"), True)
```

An empty result means the employee has no shift covering that time. Possible causes:
- no `default_shift`;
- no submitted Active Shift Assignment for that date (assignments auto-expire to Inactive daily after `end_date`);
- the punch falls outside start minus `begin_check_in_before_shift_start_time` to end plus `allow_check_out_after_shift_end_time`;
- a timezone skew (I).

Fix the shift setup, then select the check-ins in the list view and run **Fetch Shifts** (or open a check-in and click Fetch Shift). Shift data is only set when a check-in is inserted, so check-ins imported before the shift existed stay off-shift until you do this.

Check-ins with `shift` set but no `shift_start` crash grouping with `'NoneType' object has no attribute 'date'`. Re-run Fetch Shifts on them.

## E. Check-ins look right but no Attendance is created

**1. Shift Type gates:**

```python
st = frappe.get_doc("Shift Type", "General")
st.enable_auto_attendance, st.process_attendance_after, st.last_sync_of_checkin, st.auto_update_last_sync
```

If any of the first three is empty, the job returns silently.

**2. Pending check-ins against last sync:**

```python
frappe.get_all("Employee Checkin",
    filters={"shift": "General", "attendance": ["is", "not set"]},
    fields=["name", "employee", "time", "shift_actual_end", "skip_auto_attendance", "offshift"],
    order_by="time desc", limit=20)
```

| What you see | Cause | Fix |
|---|---|---|
| `time` < `process_attendance_after` | Start date set too late (often "today") | Set it on or before the first check-in |
| `shift_actual_end >= last_sync_of_checkin` | Sync is behind | Enable `auto_update_last_sync` (single device / PWA), or fix the tool's `shift_type_device_mapping` (exact names; every device in the group must push) |
| `skip_auto_attendance = 1` | A previous attempt failed | Read the reason (below), fix it, then reset the flag |
| `offshift = 1` | See D | |
| Date is a holiday | Skipped unless `mark_auto_attendance_on_holidays` | Expected, or tick it |

Reading the skip reason and resetting the flag:

```python
frappe.get_all("Comment", filters={"reference_doctype": "Employee Checkin", "reference_name": "<checkin>"}, fields=["content"])
# fix the cause (e.g. cancel a conflicting Attendance), then:
frappe.db.set_value("Employee Checkin", "<checkin>", "skip_auto_attendance", 0); frappe.db.commit()
```

The comment starts with "Reason for skipping auto attendance:". Typical reasons are an existing Attendance on that date, overlapping shift attendance, the date being before joining, or an inactive employee.

**3. Is the job running?**

```python
frappe.get_all("Scheduled Job Log", filters={"scheduled_job_type": ["like", "%process_auto_attendance%"]},
    fields=["status", "creation", "details"], order_by="creation desc", limit=5)
```

Also check `bench doctor` (scheduler enabled, workers) and the Error Log. The job runs on the **long** queue; if the long worker is missing, the hourly run never happens even though the Shift Type "Mark Attendance" button works. Manual runs with more than 1000 logs are queued as `process_auto_attendance_<shift>`.

## F. Attendance has the wrong status

```python
from hrms.hr.doctype.employee_checkin.employee_checkin import calculate_working_hours
logs = frappe.get_all("Employee Checkin", filters={"employee": "<emp>", "shift_start": ["between", ["2026-10-15 00:00", "2026-10-15 23:59"]]},
    fields=["time", "log_type"], order_by="time")
st = frappe.get_doc("Shift Type", "General")
calculate_working_hours(logs, st.determine_check_in_and_check_out, st.working_hours_calculation_based_on)
```

The call returns total hours, in time and out time.

| Pattern | Cause | Fix |
|---|---|---|
| One punch counted as Present | 0 hours and both thresholds 0 | Set `working_hours_threshold_for_absent` / `_for_half_day` |
| Odd pairs or inflated hours in Alternating mode | Duplicate punches seconds apart, a missed punch | Device duplicate-punch interval, or a Before Insert debounce Server Script |
| Pairs dropped in Strict mode | Punch codes outside the AUTO lists give no log type | Set `device_punch_values_IN` / `_OUT` or use Alternating |
| Half Day on a half holiday with normal hours | Thresholds are halved on half holidays | Expected |
| OUT ignored | OUT outside `allow_check_out_after_shift_end_time` | Widen the margin |

## G. Absent marked although the employee worked

Look for the Attendance comment "Employee was marked Absent due to missing Employee Checkins." Absent is marked for working days from `max(process_attendance_after, date_of_joining)` up to the last shift before `last_sync_of_checkin` minus `absent_buffer_days`.

Causes:
- logs synced after last sync had already passed that shift (batch or late sync with `auto_update_last_sync` on);
- the logs were off-shift;
- the wrong holiday list;
- the wrong joining date.

Fix the cause, cancel the Absent attendance (this unlinks any check-ins), untick `skip_auto_attendance` on affected logs, then run Mark Attendance on the Shift Type. To stop it recurring, raise `absent_buffer_days`, or use the tool's device mapping instead of auto update when several devices sync with lag.

## H. Duplicate or blocked attendance

```sql
SELECT name, employee, attendance_date, shift, status, docstatus FROM tabAttendance
WHERE employee = '<emp>' AND attendance_date = '2026-10-15';
```

- A manual, bulk or leave-created Attendance without a shift blocks auto attendance for that date, and the logs get skipped.
- A `default_shift` (day) plus an assigned non-overlapping shift (night) can produce two attendances on one date. Do not combine default shifts with rosters for the same employee.

## I. Timezone offset

```python
frappe.db.get_single_value("System Settings", "time_zone")
```

Compare this with the device clock and with the sync host's timezone (`timedatectl` on Linux).
- An offset of hours pushes punches out of shift windows.
- A wrong host timezone moves `last_sync_of_checkin`: too early leaves logs waiting, too late marks Absent before logs arrive.

Fix the clocks first. For existing wrong logs: cancel any linked attendance, correct `time` (blocked while attendance is linked), then run Fetch Shifts and Mark Attendance.

## Advice from old forum threads that is now obsolete

| Old advice | Now (date of change) |
|---|---|
| Server Script to update Last Sync daily | `auto_update_last_sync` on Shift Type (Dec 2024) |
| Shift is never set on holidays | Shift always fetched; `mark_auto_attendance_on_holidays` (May 2023) |
| IN and OUT at the same second rejected as duplicate | Duplicate check includes log type (Jul 2023) |
| `is_invalid` field on check-ins | Renamed `offshift`; Fetch Shift(s) actions added (Feb 2025) |
| Edit a linked check-in's time | Blocked; cancel attendance first (Mar 2025) |
| Match employees on a custom field via `employee_fieldname` | Only `name`, `employee`, `attendance_device_id` (Jun 2026) |
| Absent marked immediately | `absent_buffer_days`, default 1 (Aug 2026) |
| Call the check-in API with GET | POST only (Sep 2026) |
| Holidays from `Employee.holiday_list` / Company default | Holiday List Assignment (v16, Sep 2026 for attendance) |
| Client-script geolocation hacks | HR Settings `allow_geolocation_tracking` + Shift Location radius |
| "No overtime support" | Overtime Type, Shift Type `allow_overtime`, Overtime Slip |
