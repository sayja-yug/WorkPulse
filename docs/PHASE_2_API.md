# Phase 2, step 1 — Reports and Cashbook

The first change covers monthly reads and cash entry under `/api/v1/`. It requires no data migration. Other modules still have their existing contracts.

## What changed

| Problem | Change |
| --- | --- |
| A branch payroll request for one month could return other months. | Filter payroll runs by period start, then sum only visible employee items. Full-company queries with a month still use the same finance calculation as the ledger. |
| Invalid filters could be ignored or trigger report work before validation. | Validate month and ledger pagination before loading totals. A missing month uses the company timezone for overview and ledger. |
| Field errors inside a list became strings. | Preserve dictionaries and lists in `error.details`. The web month selector reads this structure and accepts the prior field format. |
| Two cash routes built transactions independently. | Both validate with the same serializer and save through the same transactional service using the authenticated workspace. Expense and cash amounts must be positive. |
| Partial edits could remove a category, and ordinary expenses could reference another company's category. | Scope category lookup to the workspace and preserve an omitted category on PATCH. Cash accepts UUIDs, exact codes and exact names. Unknown codes and partial names now return a field error. |

## v1 compatibility

Keep existing paths and response fields. Document incompatible changes under a new version before migrating clients. The current schema is available at `/api/schema/` and the interactive reference at `/api/docs/`.

| GET path relative to v1 | Inputs | Response |
| --- | --- | --- |
| `reports/overview/` | Optional `month`, `branch` | `success` and `data` with workforce counts and permission-dependent `financials`. A branch selection hides company totals. |
| `reports/payroll/` | Optional `month`, `branch` | `success` and `data` containing company totals for a specific month when allowed. Otherwise up to 12 scoped runs, newest first. |
| `expenses/ledger/` | Optional `month`, `page`, `page_size` | Top-level `count`, `next`, `previous`, `results` and `financials`. Totals cover the month across all pages. |

Months use YYYY-MM. Page numbers start at 1 and the ledger accepts `last`. Page size defaults to 20 and ranges from 1 to 100. Invalid inputs return HTTP 400 with field messages. A valid page beyond the result set returns HTTP 404.

For cash entries, POST to `expenses/transactions/` returns the resource directly. The older POST to `expenses/` with `CASH_IN` or `CASH_OUT` retains `success` and `data`. Both return HTTP 201 on creation.

## Local verification

Run from `backend` in PowerShell. The testing settings use an in-memory SQLite database.

```powershell
$env:DJANGO_SETTINGS_MODULE = 'config.settings.testing'
venv/Scripts/python.exe -m pytest tests/test_monthly_finance.py -q
venv/Scripts/python.exe -m pytest -q
venv/Scripts/python.exe manage.py check
venv/Scripts/python.exe manage.py makemigrations --check --dry-run
```

The contract test builds and validates the OpenAPI schema for these three GET endpoints. It does not certify unrelated endpoints. Continue module by module with existing web and mobile payload tests before changing other v1 views.

## Step 2 — Employees, Attendance and Payroll

This step keeps the existing v1 routes and paginated response keys. The shared page validator accepts positive integer pages or `last`, with up to 100 results per page. The monthly filter uses the first and last calendar dates, inclusive. Invalid inputs on the covered filters return a field in `error.details`.

| Endpoint relative to v1 | Change |
| --- | --- |
| `employees/` and `employees/export-excel/` | Validate status. Compute the three-day inactivity cutoff and last punch using the business date. Ignore future punches. |
| `attendance/`, `attendance/register/`, `attendance/daily/` | Validate date and applicable branch, personal and field filters. Count the five daily totals in one aggregate over the authorized records. |
| `attendance/mark-manual/`, `attendance/punch-employee/` | Validate employee and action fields before writing. Locked days reject edits, deletion, manual marking, punch changes and correction approval. |
| `payroll/runs/` | Optional month filters by period start. Clients can create drafts. The server controls totals and approval fields. Only draft runs accept ordinary edit or delete requests. |
| `payroll/payslips/`, `provisional/` and `hourly-earnings/` under payslips | Apply employee, branch, personal and month filters inside the authorized workforce. Hourly earnings require an employee. Issued slips use the work month. |
| `payroll/runs/policy/` | Validate partial policy changes, including boolean strings and finite positive hours and multipliers. |
| `payroll/runs/{id}/disburse/` | Validate payment date, mode and reference. Batch payment inserts in a transaction. If **any** payment exists, including a failed one, stop for reconciliation. No automatic retry or deletion. |

### Access and compatibility decisions

- Company runs, payroll policy, salary structures and payment management require company-wide scope and the corresponding permission. A branch manager with payroll viewing rights can still read authorized employee slips. Personal-only readers remain limited to themselves.
- The web client loads payslips independently of payroll runs, displays server counts and paginates each list separately. A denied company request leaves scoped slips visible. Session and business list responses include the business timezone for payment and payroll month defaults.
- The hourly rate calculation and deduction formulas are unchanged. This work does not issue historical payslips or modify any existing records.

### Local checks and limits

The local suite checks named validation errors, timezone boundaries, locked attendance, branch separation, approval rules, payment conflicts, failed write rollback and the OpenAPI definitions for the eight workforce read routes. The daily summary uses one aggregate query. The 30-employee payment test uses at most eight database statements with notification delivery mocked. Real notification work, PostgreSQL locking, live latency and full mobile interactions were outside this local test.

Run the backend checks above, or select `tests/test_workforce_api.py` for step 2. From `frontend`, run `node --test src/api/lookupCache.test.js src/api/payroll.test.js` and `npm.cmd run build`.


## Step 3 — Leave, advances, loans and notifications

### What changed

| Area | Problem | Local behavior |
| --- | --- | --- |
| Leave setup | Requests could create an employee or silently pick or create a leave type. | A personal application requires one linked employee and an active company leave type. The web form loads the company's choices. |
| Leave approval | Approval assumed 12 days, charged the first year and could overwrite attendance. | Use the recorded balance or the type's configured allowance. Split usage by calendar year. Reject overlapping requests, insufficient paid leave and conflicting attendance. Roll back every change if any year fails. |
| Half days | A half day could replace the whole attendance record. | Charge 0.5 days and keep the punches. Payroll reads approved half days separately. Hourly work uses actual hours when available. A manual present day with no times uses half the normal hours when half-day leave was approved. |
| Advances | Approved but unpaid advances reduced wages. A combined recovery could debit the wrong advance. | Only disbursed and recovering advances qualify. Apply each installment in request order, cap total recovery at available net wages and move the next eligible date to the following month. |
| Loans and reimbursements | Requests could set their own approval state and see unrelated employee data. | Scope lists and recipients to the authorized workforce. Only pending requests can be approved. Generic edits and deletion of requests are disabled. |
| Notifications | The badge counted only the current page. Delivery ignored preferences and could link an account by email. | Count all unread items in the selected company and global inbox. Preserve the first read timestamp. Respect in-app preferences. Employee delivery uses the existing account link. Manager alerts require active membership and matching scope. |

### API and workflow notes

- Lists retain the v1 pagination keys. The staff lists accept employee, branch and own filters. The API reference documents the extra fields on the list responses.
- GET `leaves/` adds pending and approved counts in `summary` and the signed-in employee's recorded current-year `balances`. No balance row is created by a read. The web form supports a single-date half day. Leave counting retains inclusive calendar days. The paid balance check is applied on approval.
- GET `advances/` adds pending and active counts plus outstanding disbursed principal. The web list shows the stored monthly deduction and remaining balance. Installments round up to a cent, with the final recovery limited to the remaining principal. A disbursement date is respected when present. Existing historical deductions are not rewritten.
- GET `advances/loans/` returns paged loans with recorded repayments. The web view loads this list on demand. The existing loan approval action activates a loan and marks it paid, so the web view asks for payment confirmation. It does not transfer funds. Loan interest and automatic payroll collection of loan installments are outside this change.
- GET `notifications/` supports `is_read` and `type`. Its `unread_count` spans the authorized inbox regardless of filters or page. In-app preferences use the notification type, for example `LEAVE` or `PAYROLL`. A company setting takes priority over a global setting. No email or SMS delivery was added.
- The web pages now show request failures, include page controls and keep workspace results separate. Payroll and leave estimates use the same hourly half-day fallback. No historical attendance, leave, payment or payslip records are backfilled.

### Local verification

Use the isolated settings in the verification section above. Run `venv/Scripts/python.exe -m pytest tests/test_step3.py -q` for the focused suite. It covers permission boundaries, invalid requests, transactional rollback across years, half days, repayment caps, duplicate decisions, notification preferences, unread totals, paging and the generated read API schema.

The tests use disposable SQLite data. They do not simulate PostgreSQL lock contention. The frontend checks cover the build and initial rendering with mocked sessions. Live deployments, mobile device interaction and production data were excluded.


## Step 4 - Organization, schedules, access and settings

| Area | Problem | Change |
| --- | --- | --- |
| Organization | The first page was presented as the entire company. Editing a department could duplicate another code. | Use server totals and page controls. Validate codes and designation names within the selected company on both create and edit. Reject deleting organization records with staff or branch roles attached. |
| Branches | Serializing a branch repeatedly fetched its manager, profile and employee count. A manager change also moved the employee. | Load managers and profiles in batches and count employees in the database. Validate coordinate pairs and positive geofence radius. Manager access follows the assigned active location. Changing the work location requires a separate employee transfer. |
| Work schedules | Counts included past, future and unrelated employees. Removal deleted assignment history. | Use the company date and the same scoped current assignment for the count and roster. Resolve older overlaps by latest start and creation time. Reject overlapping explicit intervals. Close an existing interval before a change and preserve the next scheduled change. Retry of the same assignment sends no second notification. |
| Roles and permissions | Member grants were loaded per user. Ownership elsewhere could hide a local member. | Batch inherited permissions, honor explicit empty overrides and exclude inactive accounts. Validate the selected branch and staff member on role assignment. |
| Settings | A partial save could erase payroll rules and unrelated preferences. The web and mobile clients used different weekday formats. | Merge JSON objects under a row lock. Arrays replace the supplied field. Limit policy changes to the payroll policy API. Accept full or abbreviated weekdays and store three-letter codes. Validate timezone and employee code prefix. |

### API and workflow notes

- Lists use positive page numbers or last, with a default page size of 20 and a maximum of 100. The new GET endpoints `branches/manager-options/` and `shifts/staff/` return paged, minimal selection fields. The web app requests them when the relevant dialog opens.
- GET `auth/member-grants/` and `shifts/{id}/roster/` keep the existing data array for mobile compatibility. Supplying page or page_size adds count, next and previous. Web clients use this paged form. Sensitive responses use private, no-store.
- New assignments use the company's calendar date by default. Only active employees and active shifts appear in current rosters. For an earlier start, removal ends the interval yesterday. A same-day start is cancelled. Future assignments can be cancelled individually through `shifts/assignments/{id}/`. Deactivate a schedule with history instead of deleting it.
- Overnight status follows the start and end times. Equal times are rejected. Shift creation and assignment use separate permissions.
- No migration or history rewrite is required. Existing overlapping rows remain in storage. Inspect explicit assignment intervals before correcting historical data.

### Local verification

Run `venv/Scripts/python.exe -m pytest tests/test_organization_schedules.py -q` from the backend with the isolated testing settings described above. Coverage includes company boundaries, role assignment, field validation, dates, duplicate requests, retained history, paging and generated API schemas. The query test compares one and ten populated branches and staff for branches, member grants, shifts and rosters. It measures query count. Elapsed time depends on the environment. SQLite does not exercise PostgreSQL row locking. Frontend rendering uses mocked sessions without live HTTP requests.


## Step 5 - Field Work, billing, platform reporting and audit access

This step covers the remaining field and administration APIs and the browser type checks requested after Step 4.

| Area | Problem | Change |
| --- | --- | --- |
| Field Work | The first page of general attendance was treated as verified GPS activity. The geofence indicator was always enabled. | The directory and attendance lists page independently. The new field log API limits rows to the authorized workforce, counts only matching GPS punches and reports the recorded location check. |
| Subscriptions | Fetching billing details could create a plan and paid invoice. The web page showed a fixed owner, price, validity date and payment status. | Both web and mobile reads are read-only. Show the recorded subscription, limits, available plans and invoice states. A missing subscription has its own display. |
| Platform overview | Company totals and revenue came from the first page. The API queried every plan separately. | Use database counts, a batched company preview, server-side filters, and totals from the entire authorized overview. Support sessions omit billing details. |
| Audit logs | A request could show personal activity across companies. Some changes lacked the company or nested record ID. | Require audit.view in the selected company. Use the authenticated API context to record new changes and capture nested identifiers. No older log entries are rewritten. |
| Browser app | React ref components inferred empty properties. Request settings and state fields had incomplete types. The payroll screens passed an unsupported loading property. | Declare the native element and extra React props, Axios options, browser globals, and page state. Use isLoading for payroll buttons and numeric timestamps for time arithmetic. |

### API behavior

- GET `attendance/field-logs/` returns paged records with a check-in and a total gps_count across matching records. The evidence must match the displayed check-in timestamp and include both coordinates. When a second check-in follows a checkout, the record source follows the new check-in. All prior punches remain stored. A punch without a recorded distance check does not count as a passed geofence check. The endpoint does not return coordinates, selfies or device details.
- GET `subscriptions/current/` returns a successful response with status No subscription when the company has no subscription. GET `subscriptions/invoices/` only includes invoices whose own company and linked subscription both match the request. Existing read-only aliases are preserved.
- GET `subscriptions/platform-overview/?preview=true` includes at most two example companies per plan along with complete active totals. Without preview the existing mobile response includes all eligible companies. Monthly recurring revenue is the monthly equivalent of active subscriptions on active plans at active companies. Annual pricing retains the existing fallback to twelve monthly charges if the annual price is zero. These are plan estimates. Invoice payment status is reported separately.
- GET `businesses/` accepts search, state (ACTIVE or SUSPENDED) and a billing-admin plan filter. The web status action sends expected_active to detect stale updates. Successful changes invalidate the company selector cache.
- GET `audit-logs/` requires a selected company and audit.view. Unscoped historical rows are excluded.

### Local checks

Run `venv/Scripts/python.exe -m pytest tests/test_step5.py tests/test_mobile_admin.py -q` under isolated testing settings. The suite includes missing billing data, cross-company access, pagination, audit attribution, field attendance, platform summaries, query counts and API schemas.

From frontend, run `npm.cmd run typecheck`, `node --test src/api/lookupCache.test.js src/api/payroll.test.js` and `npm.cmd run build`. The JavaScript configuration checks browser code under src. Node tests run separately. Mock rendering is independent of live services. No production performance or real payment processing is tested.


## Step 6 - Sign-in, session loading and company switching

| Area | Problem | Change |
| --- | --- | --- |
| Sign-in | Token issuance and last-login updates ran before the selected company was checked. The web app fetched the same profile again after login. | Authenticate, verify the workspace, then issue credentials. The browser requests the complete session in the login response. |
| Company context | The profile could describe a different branch or role from the selected workspace. A closed company could appear in the selector. | Use active memberships and active companies for selection. Compute role, permissions and branch for the same company and return the new context after switching. |
| Company list | Employee totals, owner and roles could trigger extra database reads per company. | Aggregate employee totals and load owners, subscription plans and the user's active roles in batches. The legacy list keeps its array shape. |
| Token refresh | Parallel requests could reuse a rotated token. The browser discarded the replacement refresh token. | Share one refresh per session, save both replacement credentials and retry a rejected request at most once. Coordinate across tabs with Web Locks where available. Temporary server errors preserve the local session. |
| Workspace changes | Delayed responses and retries could reach a different company. Logout only cleared local state. | Bind each authenticated request to its sign-in and company. Discard late results after a change. Reset the workspace UI and lookup cache on switching. Clear credentials immediately at logout and request server revocation when online. |

### API compatibility

- POST `auth/login/?include=session` adds the same session fields returned by GET `auth/me/?include=session` alongside access and refresh. Omitting include keeps the existing login and profile response shapes. The browser can still load the profile separately when an older server omits the expanded payload.
- The selected active company takes precedence, followed by the saved active membership and then the first available membership. Explicit unavailable login and switch targets are rejected. An ordinary account without an active membership receives no company permissions. The explicit platform option verifies platform access.
- When a user has several roles, the displayed role follows the server's explicit order, with platform and company-wide roles ahead of branch and employee roles. Permission checks still use the server's grants.
- GET `auth/me/businesses/` keeps the directory format. POST `auth/me/switch-business/` retains business_id, business_name, roles and permissions and adds the matching profile and branch. A switch resets page state without reloading the browser tab. Other tabs reload on a sign-in or company change.
- Session responses use private, no-store. Sign-out is best effort when offline or when the access token has already expired. Browser storage is still cleared. No database migration or production data changes are needed.

### Local verification

Run `venv/Scripts/python.exe -m pytest tests/test_step6.py tests/test_session_startup.py -q` under the isolated SQLite testing settings. These tests exercise real local authentication, token rotation, sign-out, invalid selections, legacy responses, schema generation and query counts at two and twelve companies.

Run `node --test src/api/lookupCache.test.js src/api/payroll.test.js src/api/session.test.js`, `npm.cmd run typecheck` and `npm.cmd run build` in frontend. Session tests use an in-memory Axios adapter and a simulated browser lock. They cover eight parallel requests, delayed responses, tab coordination, account changes and temporary failures. They do not measure live network latency.


## Step 7 - Dashboards, attendance reports and workday punches

The company dashboard, workforce lists and Reports overview now share the same definitions of attendance for the active roster in the selected company and branch. Today follows the company timezone.

| Problem | Change |
| --- | --- |
| An inactive employee could contribute to today's trend after disappearing from today's count. | The current chart point uses the same count as the card. Earlier days and punch exports retain historical records. |
| On-duty staff, holidays and days off counted as absences. | Present includes PRESENT, HALF_DAY and ON_DUTY. Paid and unpaid leave count as leave. Recorded weekly offs, holidays and compensatory offs remain in the active roster and are excluded from absences. An unmarked active employee still counts as absent. |
| A misspelled branch-list flag could return bank fields to a bank-authorized user. | Parse branches_only as a boolean, reject invalid input and select only branch IDs and names when requested. All report responses use private, no-store. |
| The punch report loaded whole employee profiles and built the entire CSV response in memory. | Select only the displayed fields. Iterate through the query in batches of 500 and stream CSV in chunks. The browser still receives a file download. |
| The web dashboard could use an old open punch or submit a second punch after another device had updated the record. | Both web workday controls use the server day and attendance version. Refresh after success, conflict or error. Punches cannot overwrite full-day paid or unpaid leave or locked attendance. |

### API behavior

- GET `reports/punches/`, `reports/workforce/` and `reports/bank-details/` retain their existing JSON formats. Page size defaults to 10, with a maximum of 50. A malformed page, group, branch UUID, date, download type or branch-list flag returns a field-specific 400. An unavailable branch remains a 403. An out-of-range page returns 404.
- GET `reports/punches/?download=csv` exports all matching rows in the table's order across pages. Date filters apply to the table and export. The dashboard cards and seven-day trend remain anchored to today. GET `reports/attendance/` defaults to month-to-date.
- GET `reports/me/` retains the personal dashboard sections allowed by the user's grants. With `?include=attendance` the server reads at most one recent attendance row and skips payroll, shift and leave queries. A still-open punch from yesterday is eligible for checkout.
- Web check-in and checkout send `X-Attendance-Day` and `X-Attendance-Version` from the snapshot. Stale conditional requests return 409. Older clients may still omit both headers. The browser reads the workday again before offering the next action.

### Local verification

Use `config.settings.testing` with the in-memory SQLite database. Run `venv/Scripts/python.exe -m pytest tests/test_dashboard_reports.py tests/test_personal_overview.py tests/test_mobile_attendance.py -q` from backend. Tests cover scoped summaries, history, validation, permissions, OpenAPI, query counts, streamed CSV and conditional attendance changes. From frontend run `node --test src/api/workday.test.js`, `npm.cmd run typecheck` and `npm.cmd run build`. These checks do not measure production latency or PostgreSQL lock behavior.


## Step 8 - Attendance sheet, work hours and employee history

The Attendance page and employee profile use one shared panel. All changes are local and require no migration. The original attendance list and the default mobile register remain available.

| Problem | Change |
| --- | --- |
| The browser joined the first employee page with the first attendance page. A missing row appeared unmarked. | The daily roster reads active staff in pages, including unmarked employees, and loads their matching attendance in one batch. The same response provides branch choices and the full scoped count. |
| The employee profile and personal page summed only the displayed logs. | The server calculates the current day, Monday-to-date and month-to-date from a separate bounded date range for one authorized employee. Totals do not change with the history page. |
| Local device dates could differ from company dates. | Use the company's timezone for dates, grouping and punch times. An overnight shift stays on its starting date. Yesterday's open shift can be checked out even on the first day of a new month. |
| A button on a past log could change today's record. | History rows are read-only. The current roster and employee profile use the workday and version reviewed by the user. Stale submissions trigger a refresh. Only active employees can receive team punches. |
| Loading history also fetched sensitive fields and all punch metadata. | Restrict selected columns. Employee profiles prefetch just the punch type and timestamp for each event on the requested page. |
| Browser coordinates could contain more decimal places than the API accepted. | Match the API precision and send no coordinates when the browser cannot supply them. |

### API behavior

- GET `attendance/register/?active=true` returns the active roster. Omitting active keeps the previous all-status register. Rows include recorded working_hours. The can_mark flag reflects permissions, employment status and the current workday. The user can filter within their allowed branches.
- GET `attendance/history/` returns scoped paginated logs with the company day, timezone and branch choices. The branch filter is applied before paging. Page size defaults to 20 and accepts 1 through 100.
- GET `attendance/history/?own=true` adds a summary for the linked employee. GET `attendance/history/?employee=<uuid>` returns the selected employee's summary, current roster row and limited punch events. Combining own and employee returns 400. Employees outside the visible roster return 404 and inaccessible branches return 403.
- Hours are recorded work for present, half-day and on-duty attendance. A positive stored duration takes priority. Otherwise a completed, ordered pair of timestamps supplies the duration. Future dates and policy estimates for manual entries do not enter the totals. Payroll calculations and existing data are unchanged.

### Local verification

Run the isolated SQLite tests under `config.settings.testing` with `venv/Scripts/python.exe -m pytest tests/test_workforce_api.py tests/test_mobile_attendance.py -q` from backend. The checks include 31 days across multiple pages, a month boundary, permission and branch restrictions, duplicate punches, schema validation and query counts for small and large pages. The frontend tests include `node --test src/api/workday.test.js`. The build and simulated rendering checks do not measure live browser or production latency.


## Step 9 - Attendance corrections and payroll review

This step covers requests against an existing attendance record. In Attendance, select All Logs for team history or use the employee's personal logs. Select Request change on an eligible row, enter the proposed times in the company timezone and give a reason. Reviewers open Corrections to compare the original attendance with the proposal, add notes and approve or reject it. The same controls are available on the employee profile's Attendance tab.

| Problem | Change |
| --- | --- |
| The client supplied historical punch values. Approval could change timestamps while leaving the old duration in payroll. | The server takes the original status and times from the locked attendance record. Approval updates working and overtime hours in the same transaction as the decision. The original punch events remain unchanged. |
| A request could be approved repeatedly, edited directly or deleted with the parent attendance. | A request moves from pending to approved or rejected once. A second request for the same record must wait until the first is decided. The API prevents deleting or moving attendance with correction history. |
| No rejection action existed. | A different authorized reviewer can reject an invalid or stale request without changing attendance. Decisions retain the reviewer, time and notes. |
| Correcting a shift after payroll calculation left the reviewed figures eligible for approval. | A later approved correction within a calculated employee's period requires Re-calc before payroll approval. The guard runs before advance deductions and payslip generation. Corrections cannot modify an employee's approved or locked payroll period. |
| Loading request lists could fetch the employee separately for each request. | Scope by company and permitted workforce, load employee names in the list query, page results, and return private, no-store responses. History indicates pending and protected records without per-row API calls. |

### API and workflow

- POST `attendance/corrections/` accepts attendance, corrected_status, reason and proposed corrected_check_in and corrected_check_out. An omitted time uses the stored punch. The web form sends expected_version from history. Older clients may omit it. Client-supplied originals, status and review metadata are ignored.
- The form supports PRESENT, HALF_DAY and ON_DUTY. A correction requires a completed shift, with a start on the attendance date and an end no later than the current time. Overnight checkout is supported up to 24 hours after the start. Timestamps without offsets are interpreted in the company timezone. Full-day leave stays in Leave Management.
- GET `attendance/corrections/` accepts status, branch, employee, own, page and page_size. The default page contains 20 records with a maximum of 100. The can_review flag requires attendance.approve, a pending request, and a reviewer who is neither the requester nor the employee concerned.
- PATCH `attendance/corrections/{id}/approve/` and `attendance/corrections/{id}/reject/` accept optional review_notes. Stale approvals and duplicate submissions or decisions return 409. A rejected request can be replaced. Direct editing and deletion of requests are disabled.
- For an affected payroll run in Review, select Re-calc and inspect the revised amounts before approval. No run is automatically approved, paid or reopened. No existing records are backfilled. No migration is required.

### Local checks

Run `venv/Scripts/python.exe -m pytest tests/test_attendance_corrections.py -q` under `config.settings.testing` from backend. Coverage includes missing and overnight punches, review permissions, conflicting updates, closed payroll periods, half-day overtime, query counts, schema generation, recalculation and payslip issuance. From frontend run `node --test src/api/corrections.test.js`, `npm.cmd run typecheck` and `npm.cmd run build`. Local SQLite and simulated UI checks do not establish production performance, PostgreSQL lock behavior or live browser behavior.
