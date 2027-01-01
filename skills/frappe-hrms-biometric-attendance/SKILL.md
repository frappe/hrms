---
name: frappe-hrms-biometric-attendance
description: Set up, integrate and troubleshoot biometric attendance devices (ZKTeco, eSSL, Hikvision, Anviz, CAMS and others) with Frappe HR. Covers choosing an integration path, configuring Employees and Shift Types, installing and running the frappe/biometric-attendance-sync-tool, pushing logs from custom middleware via the check-in API, how check-ins become Attendance, and a step-by-step troubleshooting tree for "no check-ins", "wrong time", "no employee match", "off-shift", "attendance not marked", "wrong status" and "absent marked wrongly". Use whenever a task mentions biometric, fingerprint or face devices, punch logs, Employee Checkin, auto attendance or the sync tool. Load frappe-hrms-foundations first for general HRMS context.
---

# Biometric Attendance with Frappe HR

Most attendance rollouts involve a biometric device, and most "attendance is broken" reports trace back to a short list of configuration mistakes. This skill gives you the pipeline, the setup, and a troubleshooting tree in which every step has an exact check.

Verified against HRMS v17 develop (Oct 2026) and `frappe/biometric-attendance-sync-tool` master, and distilled from ~330 Frappe Forum threads. Thread ids in brackets are discuss.frappe.io topic ids. For the step-by-step diagnosis with console snippets, load `references/troubleshooting.md`.

## 1. The pipeline (know this before anything else)

**HRMS never talks to a device.** It only turns **Employee Checkin** records into **Attendance**. Any device works once its punches reach the check-in API.

```
Device ──(pull over LAN, push to cloud, DB export, CSV)──► middleware
   └─► POST add_log_based_on_employee_field ──► Employee Checkin (shift fetched on insert)
         └─► hourly_long job: Shift Type auto attendance ──► Attendance (Present / Half Day / Absent)
```

Stage by stage:

1. **Device to middleware.** The middleware is one of:
   - the Frappe sync tool (pyzk, TCP 4370, ZK protocol);
   - a vendor cloud (CAMS, ZKBio Time / BioTime API, Hikvision ISAPI);
   - a SQL bridge (vendor software database);
   - a manual CSV import of Employee Checkin.
2. **Middleware to HRMS.** `POST /api/method/hrms.hr.doctype.employee_checkin.employee_checkin.add_log_based_on_employee_field`. The employee is matched on `Employee.attendance_device_id`.
3. **On insert**, the check-in gets its shift (`fetch_shift`). Punches outside every shift window get `offshift = 1` and no shift.
4. **Auto attendance** (`hourly_long` queue) processes check-ins of a shift once the shift's actual end is before the Shift Type's `last_sync_of_checkin`.
5. **Absent** is marked for working days with no check-ins, after a buffer.

## 2. Choose the integration path

| Situation | Path |
|---|---|
| ZKTeco or eSSL (most models speak ZK protocol) on the same LAN as some always-on machine | **Sync tool** on that machine (Linux box, Raspberry Pi, Windows PC). Needs only outbound HTTPS to the site. |
| Site on Frappe Cloud or any remote server | The sync tool must run **on the device's LAN**; the cloud server cannot reach LAN IPs. Multiple branches: one tool per branch, or a VPN (74807, 129753). |
| Push-only or new ZKTeco firmware (SpeedFace, some MiniAC), or the device is managed by ZKBio Time / BioTime | Pull from the BioTime REST API (`POST /api-token-auth/`, then `GET /iclock/api/transactions/?start_time=...`) and post to the HRMS API (114994, 161653). pyzk often times out or decodes garbage on these devices. |
| Device supports HTTP push to a cloud | CAMS (camsunit.com, paid per device) posts to ERPNext with an API key (30257, 86012). Check the device is listed by CAMS first. |
| Hikvision | No ZK protocol. Poll ISAPI `/ISAPI/AccessControl/AcsEvent` with digest auth from a LAN process, or use a community app (156831, 156913). |
| Anviz, eSSL eTimetrack, other vendor software with a database | Read the vendor DB (MS SQL / Postgres) on a schedule and post to the API (54849, 147312). |
| No integration possible | Export CSV from the device, then use Data Import on Employee Checkin (columns `employee` or a matched ID, `time`, `log_type`). |

There is no ADMS / iclock push receiver in core HRMS.

## 3. HRMS-side setup (do this first, whatever the path)

1. **Employee:** set `attendance_device_id` to exactly the device's user ID (enrol number), including any leading zeros or vendor formatting. It is unique per employee. Employee `status` must be Active.
2. **Shift Type** for each work pattern:
   - `start_time`, `end_time`. Start later than end means a night shift; the attendance date is the shift start date.
   - Check-in window: `begin_check_in_before_shift_start_time` and `allow_check_out_after_shift_end_time` (default 60 minutes each). Shift length plus both margins must stay under 24 hours.
   - `determine_check_in_and_check_out`:
     - **"Alternating entries as IN and OUT during the same shift"** is safest with biometric devices, because it ignores log type.
     - "Strictly based on Log Type in Employee Checkin" requires every log to carry IN or OUT, otherwise the API throws.
   - `working_hours_calculation_based_on`: first check-in to last check-out, or every valid pair.
   - Thresholds: `working_hours_threshold_for_half_day` and `working_hours_threshold_for_absent`. Set them, or a single punch (0 hours) counts as Present.
   - Late and early marks: `enable_late_entry_marking` with `late_entry_grace_period`, and `enable_early_exit_marking` with `early_exit_grace_period`.
   - **`enable_auto_attendance`**, plus **`process_attendance_after`** set on or before the first check-in you want processed.
   - **`last_sync_of_checkin` strategy:**
     - One device, or PWA / manual check-ins: tick `auto_update_last_sync`. The hourly job sets it to the shift's actual end plus one minute.
     - Several devices that sync with lag: leave it off and let the sync tool push it per device group (section 4).
   - `absent_buffer_days` (default 1) delays absent marking. 0 is only allowed with `auto_update_last_sync`.
   - `mark_auto_attendance_on_holidays` if work on holidays should create attendance.
   - `holiday_list`, if this shift's holidays differ from the employee's.
3. **Shift for every employee:** `Employee.default_shift`, or an active submitted Shift Assignment (or Shift Schedule Assignment). Without one, check-ins are off-shift and no Absent is marked.
4. **Holiday List Assignment** for the company (and employees who differ). See frappe-hrms-foundations.
5. **API user** for the integration: a dedicated System User with the **HR User** role, plus an API key and secret (User > Settings > API Access).
   - HR User can create check-ins, write their `time` field, read Employee and write Shift Type.
   - **Do not use an Employee-role user.** `Employee Checkin.time` is permission level 1, which the Employee role cannot write, so Frappe silently resets every punch to the server's current time (123328, 147312).
   - Keep the user's language English: the sync tool matches English error text.
6. **Geolocation:** if `HR Settings.allow_geolocation_tracking` is on, **every** check-in, biometric included, must send non-zero latitude and longitude, otherwise "Latitude and longitude values are required for checking in." Either give each device real coordinates or leave tracking off. Shift Location radius checks also apply to device punches when the assignment has a `shift_location`.
7. **Timezones:** the device clock, the sync host's timezone and `System Settings.time_zone` must all agree.
   - Check-ins are stored as the naive local time sent.
   - The sync tool computes `last_sync_of_checkin` from the **host's** clock.
8. **Background jobs:** the scheduler must be enabled and a **long-queue worker** running (`hourly_long`). The "Mark Attendance" button on Shift Type works without them, which hides the problem.

## 4. The sync tool (frappe/biometric-attendance-sync-tool)

It is **not a Frappe app**. Never `bench get-app` it; `git clone` it outside the bench (88732).

**Install (Linux)**

```bash
git clone https://github.com/frappe/biometric-attendance-sync-tool
cd biometric-attendance-sync-tool
python3 -m venv venv && venv/bin/pip install requests pickledb pyzk   # PyQt5 only for the GUI
cp local_config.py.template local_config.py
```

Use Python 3.10+. The requirements are unpinned, and the code uses the pickledb 1.x API (`PickleDB(path)`).

**`local_config.py`, every key**

```python
ERPNEXT_API_KEY = '...'
ERPNEXT_API_SECRET = '...'
ERPNEXT_URL = 'https://hr.example.com'   # base URL only, no trailing slash, no method path
ERPNEXT_VERSION = 15                     # template ships 13: anything <= 13 calls erpnext.hr... and 404s on v14+
PULL_FREQUENCY = 60                      # minutes between runs
LOGS_DIRECTORY = '/opt/bio-sync/logs'    # use an absolute path (relative breaks under services)
IMPORT_START_DATE = '20261001'           # quoted 'YYYYMMDD' string or None; an int is silently ignored

devices = [
    {'device_id': 'HO_ENTRY',            # unique, no spaces; stored on each check-in
     'ip': '192.168.1.201',              # give the device a static IP / DHCP reservation
     'punch_direction': 'AUTO',          # 'AUTO' | 'IN' | 'OUT' | None
     'clear_from_device_on_fetch': False,  # keep False: device is wiped before the push succeeds
     'latitude': 12.9716, 'longitude': 77.5946},  # required keys; real values if geolocation tracking is on
]

shift_type_device_mapping = [
    {'shift_type_name': ['General', 'Night'], 'related_device_id': ['HO_ENTRY']},
]
allowed_exceptions = [1, 2, 3]           # 1 no employee, 2 inactive employee, 3 duplicate: logged and skipped
# device_punch_values_IN = [0, 4]; device_punch_values_OUT = [1, 5]   # AUTO mapping, override if needed
```

Behaviour that matters:

- **Connection:** the tool connects with `ZK(ip, port=4370, timeout=30)`. Port and timeout are hard-coded and **no Comm Key is passed**, so set the device Comm Key to 0, or patch the call to add `password=<key>`. pyzk pings first, so blocked ICMP fails the connection (patch to `ommit_ping=True`).
- **`punch_direction` mapping:**
  - `AUTO`: punch codes 0 and 4 become IN, 1 and 5 become OUT, any other code becomes no log type.
  - `None`: no log type is sent at all.
- **Posting:** it posts JSON with `employee_field_value` (device user ID), `timestamp` (device local time), `device_id`, `log_type`, `latitude`, `longitude`. It never sends `employee_fieldname`, so matching is always on `attendance_device_id`.
- **Errors:**
  - Allowlisted errors (codes 1, 2, 3) are logged and skipped.
  - **Any other error stops that device's batch** with "API Call to ERPNext Failed." This covers: log type required, geolocation, 403, 500, SSL, network.
  - The batch is kept in `<device_id>_<ip>_last_fetch_dump.json` and retried on the next run before any new pull.
- **Last sync:**
  - For each mapping row, once **every** listed device has pushed successfully, the tool sends `PUT /api/resource/Shift Type/<name>` with `last_sync_of_checkin` = the earliest pull time of those devices.
  - One failing device freezes attendance for every shift in its group.
  - Shift names must match exactly.
- **Resume:**
  - The tool resumes after the last line of `attendance_success_log_<device_id>.log`. `IMPORT_START_DATE` only moves the start later, never earlier.
  - To backfill older punches, move that log aside; duplicates then return as code 3 and are skipped.
- **Logs** in `LOGS_DIRECTORY`:
  - `logs.log`
  - `error.log`
  - `attendance_success_log_<id>.log`
  - `attendance_failed_log_<id>.log`
  - `status.json`, with `<id>_pull_timestamp`, `<id>_push_timestamp` (null means a push is pending or failed) and `<shift>_sync_timestamp`.

**Run it as a long-lived service**

`python3 erpnext_sync.py` loops forever and runs every `PULL_FREQUENCY` minutes. Run exactly one instance.

- **Linux:** a systemd unit with `WorkingDirectory=` set to the tool folder, `ExecStart=<venv>/bin/python erpnext_sync.py` and `Restart=always`.
  - Alternative: cron every minute with `cd /path && venv/bin/python -c 'from erpnext_sync import main; main()'`. `main` throttles itself.
  - A cron job without the `cd` cannot import `local_config` (120013).
- **Windows:**
  - Service: `pip install pywin32`, then `python erpnext_sync_win.py install` from an **elevated** prompt (service `ERPNextBiometricPushService`). Use an absolute `LOGS_DIRECTORY`, because services start in System32 (65318).
  - Task Scheduler running the script every few minutes is a reliable fallback.
- **GUI** (`gui.py`): it writes a config without `ERPNEXT_VERSION`, latitude or longitude, and then crashes with KeyError. Prefer hand-editing `local_config.py`.

## 5. Custom integrations (vendor cloud, SQL, middleware)

Post each punch:

```http
POST /api/method/hrms.hr.doctype.employee_checkin.employee_checkin.add_log_based_on_employee_field
Authorization: token <api_key>:<api_secret>
Content-Type: application/json

{"employee_field_value": "1003", "timestamp": "2026-10-16 09:55:43", "device_id": "HO_ENTRY",
 "log_type": "IN", "latitude": 12.97, "longitude": 77.59}
```

Rules:

- **POST only.** GET is rejected.
- `employee_fieldname` may be `attendance_device_id` (default), `name` or `employee`. Custom lookup fields are no longer allowed.
- **Timestamp format:** naive local `YYYY-MM-DD HH:MM:SS` in the site's timezone.
  - Timezone offsets are not converted.
  - Epoch integers do not parse.
- **Advance `last_sync_of_checkin`** after each batch with `PUT /api/resource/Shift Type/<name>`, or enable `auto_update_last_sync`.
- **Inside a Frappe app or bench console:** call `add_log_based_on_employee_field(...)` directly, or `frappe.get_doc({"doctype": "Employee Checkin", ...}).insert()`.
- **Debouncing:** core has none. Repeated punches seconds apart are all stored (the duplicate check is exact employee + time + log_type). Set the device's duplicate-punch interval, or add a Before Insert Server Script that drops a log within N minutes of the previous one.

## 6. Go-live checklist

- [ ] Every active employee has `attendance_device_id` matching the device, and a default shift or active assignment.
- [ ] API user has HR User, an English language setting, and a working key (test with `GET /api/method/frappe.auth.get_logged_user`).
- [ ] One test punch per device appears in Employee Checkin with the correct `time`, `employee`, `shift` and `offshift = 0`.
- [ ] Shift Type: auto attendance on, `process_attendance_after` set, last-sync strategy chosen, thresholds set.
- [ ] Scheduler enabled, long worker running; next hour's Scheduled Job Log for `process_auto_attendance_for_all_shifts` shows Complete.
- [ ] A full day processed: compare Attendance against the device's own report for 5 employees, including a night shift and a single-punch case.
- [ ] Sync tool runs as a service and survives a reboot; `clear_from_device_on_fetch` is False; the device has a fixed IP.
- [ ] If payroll is attendance based, `Payroll Settings.payroll_based_on = Attendance` and `consider_unmarked_attendance_as` agreed.

## 7. Fast symptom index

| Symptom | Most likely cause | Go to |
|---|---|---|
| Nothing reaches Employee Checkin | Device unreachable, Comm Key, `ERPNEXT_VERSION` 13, bad key/URL, a non-allowlisted error halting the batch | troubleshooting A |
| Every punch has the time it was synced | API user lacks permission level 1 write on `time` (Employee role) | troubleshooting B |
| "No Employee found ... 'attendance_device_id'" | `attendance_device_id` differs from the device user ID | troubleshooting C |
| Check-ins with no shift / off-shift | No default shift or active assignment at that time, punch outside margins, wrong timezone | troubleshooting D |
| Check-ins fine, no Attendance | `last_sync_of_checkin` behind, `process_attendance_after` too late, `skip_auto_attendance` set, long worker down, holiday | troubleshooting E |
| Wrong status (Present for one punch, Half Day) | Thresholds unset, odd number of punches, log types missing in Strict mode | troubleshooting F |
| Absent although the employee punched | Logs arrived after last sync passed that shift, off-shift logs, holiday list | troubleshooting G |
| Two attendances or "Attendance already marked" | Manual/bulk attendance on that date, default shift plus a non-overlapping assigned shift | troubleshooting H |
| Times shifted by hours | Device, host and site timezones differ | troubleshooting I |

## 8. Gaps to set expectations on

These are not available out of the box:

- No ADMS / iclock receiver; the sync tool has no Comm Key, port or UDP options.
- No punch debouncing and no missed-punch report.
- No automatic checkout for a missing OUT.
- No late-mark penalties in payroll. Use a Server Script plus Additional Salary; recipe in frappe-hrms-foundations `references/payroll.md`.
- Only one `attendance_device_id` per employee.
- Late logs never revise a submitted Attendance: cancel it, untick `skip_auto_attendance` on the skipped logs, and re-run.
- There is no toggle to stop Absent marking for employees with no check-ins.
