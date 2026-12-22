# Mobile implementation checklist

The source specification is [FLUTTER_APP_PROMPT.md](FLUTTER_APP_PROMPT.md). Each step should have its own working build and tests before proceeding.

| Step | Web reference | Mobile scope | Status |
| --- | --- | --- | --- |
| 1 | /login company selector | Public directory, search, selection, refresh and recovery | Implemented |
| 2 | /login and /select-business | Sign-in, secure token rotation, session recovery, business switching, logout | Implemented |
| 3 | / and /notifications | Role-aware dashboards and notifications | Implemented |
| 4 | /attendance and /field-management | Personal punches, geofence and authorized team views | Implemented |
| 5 | /employees, /employees/:id, /organization, /settings | Employee and branch management | Implemented |
| 6 | /shifts and /leaves | Rosters and leave workflows | Implemented |
| 7 | /payroll, /advances, /cashbook and /expenses redirect | Financial workflows | Implemented |
| 8 | /reports, /roles, /subscription, /testing-panel and /platform/* | Reports and administration | Implemented |
| 9 | Android readiness | Adaptive Home shortcuts, resume request throttling, tenant switching and release configuration | Debug build tested, production signing pending |
| 10 | Signed-in Samsung checks | Personal workspace navigation and API responses | Verified for the connected account |
| 11 | Standalone Android | Render HTTPS configuration, network setup and server compatibility | Profile APK installed, company picker verified without USB forwarding |
| 12 | Render backend | Mobile API version 1, employee metadata, attendance register and guarded actions | Live, verified on Samsung over HTTPS |
| 13 | Permissions and actions | Punches, employees, leave decisions and billing | Automated tests with simulated data |
| 14 | Android release | Signed APK 0.1.0+1, com.arborisgroup.workpulse | Verified and launched on Samsung SM-A266B |
| 15 | WorkPulse branding | Adaptive icon, native splash, loading screen and shared sign-in header | Signed 0.1.1+2 installed over 0.1.0 on Samsung |
| 16 | Dashboard | Personal and team attendance cards, shortcuts and labeled phone navigation | Signed 0.1.2+3 verified on Samsung |
| 17 | Personal attendance | Company clock, elapsed shift time, GPS status and punch controls | Signed 0.1.3+4 installed on Samsung |

## Step 1 contract

The website's Login.jsx uses GET /api/v1/businesses/public-list/ without a token or business header. The response has success and data fields. Each active company provides id, name, city and slug. The picker uses the UUID for selection and displays the name and optional city. The slug is unused. Search is local. Retry and refresh repeat the read. No account or tenant mutation occurs.

The tests in test/widget_test.dart cover URL normalization, malformed and empty responses, nullable city, search, selection and retry. For manual verification, search for an existing company, select it, clear the selection, then disable connectivity and refresh to check recovery.

## Step 2 contract

All paths below are relative to /api/v1/. An explicit selection is a login hint only. Server membership and grants are authoritative.

| Action | Request | Result |
| --- | --- | --- |
| Sign in | POST auth/login/ with email, password and optional business_id | data.access, data.refresh and optional active_business_id |
| Restore | GET auth/me/?include=session with bearer token and optional X-Business-ID | user, businesses, active_business_id, roles and permissions |
| Refresh on 401 | POST auth/token/refresh/ with refresh | Raw access and rotated refresh saved together, one retry |
| Switch | POST auth/me/switch-business/ with business_id | Verify returned ID and reload profile with new tenant header |
| Sign out | POST auth/logout/ with current refresh and bearer token | Request revocation and clear local credentials |

test/session_test.dart uses simulated Dio responses and in-memory storage. For a device check, use an authorized account, restart the app to confirm restoration, switch between available memberships and sign out. Verify the company picker returns after restarting. Registration and admin workflows are outside this step.

## Step 3 contract

Home loads after the signed-in session is resolved. An account change disposes the old dashboard. The client requests only reports allowed by the session, with server-side authorization and branch scoping.

| Screen | API under /api/v1/ | Data and access |
| --- | --- | --- |
| My workday | GET reports/me/ | Employee and field staff, or members without team reporting grants. Linked profile, local punches, shift, leave balances and latest payslip reference when returned. |
| Team overview | GET reports/overview/ | report.view. Workforce and authorized payroll or expense totals. |
| Team attendance | GET reports/punches/?page_size=5 | attendance.view_reports. Counts, seven-day trend and latest five punches. |
| Platform | GET subscriptions/platform-overview/ | Platform administrators. Company and employee totals. |
| Notifications | GET notifications/?page=N | Signed-in user's selected company and global messages. Standard paginated results with next. |
| Read one | POST notifications/{id}/read/ | Update after the server confirms success. |
| Read all | POST notifications/mark-all-read/ | All pages for the authenticated scope. |

Tests cover endpoint choice and visible sections by role, paginated messages, read actions and switching between companies. Server tests in backend/tests/test_notification_scope.py use mocked queries without writing to the shared database. No push messaging or attendance writes are part of this step.

## Step 4 attendance and field staff

Open Attendance from the dashboard with attendance.view or attendance.mark_own. The app uses server business dates and the company time zone. The employee and field employee screens show only personal records. Other users with attendance.view can open Team. The server applies workforce_scope before filters and pagination.

| Action | API under /api/v1/ | Contract |
| --- | --- | --- |
| Current state | GET reports/me/ | linked, can_punch, geofence_radius, attendance.current, version and locked |
| Personal history | GET attendance/?own=true&page=N | attendance.view, otherwise recent records from the personal overview |
| Team and field register | GET attendance/register/ | attendance.view, optional date, branch, field, search, page. Includes unmarked employees. |
| Personal punch | POST attendance/check-in/ or attendance/check-out/ | attendance.mark_own, coordinates and accuracy when attached, optional multipart selfie |
| Team punch | POST attendance/punch-employee/ | attendance.mark, employee_id and IN or OUT, restricted to the scoped workforce |

Mobile writes send X-Attendance-Day and X-Attendance-Version from the displayed record. A stale, locked, completed or conflicting record returns 409. The app reloads after each attempted write. It never automatically repeats an ambiguous write. Only an explicit authentication rejection can trigger a token refresh and retry.

The mobile app requests a foreground position for a branch with a configured radius. Other workplaces may attach a position voluntarily. The server records an out-of-radius punch with is_valid=false. A selfie is optional and sent only on confirmation. The app performs no background location tracking. Team punches do not attach the manager's location or photo.

Use the matching Django code for the roster and version checks. No migrations are needed. Validate camera, denied permissions, service-off recovery, and an actual punch cycle on a dedicated test account before rollout. The automated tests use simulated requests and do not create production punches.

## Step 5 People and company settings

People is visible to non-platform company members with directory or organization access. Employee searches and export share the same filters. Changing a company disposes the tab. Live writes always go through authenticated Django endpoints and require server authorization.

| Flow | API under /api/v1/ | Permission or behavior |
| --- | --- | --- |
| Directory | GET employees/ and employees/metadata/ | employee.view, search, status, branch, department, designation and page |
| Employee profile | GET employees/{id}/ and employees/{id}/history/ | Employment details and history, salary gated by payroll.view, masked bank information gated by employee.view_bank |
| Add or edit | POST employees/ and PATCH employees/{id}/ | employee.create or employee.update. Invitations opt in with role.assign. Shift selection on creation needs shift.assign. |
| Transfer | POST employees/{id}/transfer/ | employee.transfer, changed branch_id or department_id and optional notes |
| Status | POST employees/{id}/activate/, deactivate/ or terminate/ | employee.deactivate, explicit confirmation |
| Spreadsheets | GET employees/export-excel/ or employees/sample-template/, POST employees/import-excel/ | Export with employee.view. Template and import with employee.create. Import accepts XLSX or CSV, can partially succeed and reports skipped rows. |
| Organization | GET and POST branches/, branches/departments/, branches/designations/ and PATCH detail paths | business.view or business.update to browse, business.update for changes. Assigning a linked employee as branch manager also checks role.assign. |
| Company | GET and PATCH businesses/{id}/ | Contact, address, currency, time zone and working days. Changes require business.update. |
| Holidays | GET and POST attendance/holidays/ and PATCH detail paths | Organization access plus attendance.view for listing and attendance.mark for edits |

The employee editor sends only changed fields. It uses separate actions for transfers and status updates. Tests in test/people_test.dart use simulated data. Verify file selection, permission-specific access, and write workflows with dedicated test accounts before rollout. See Step 6 for leave and shift management.

## Step 6 Shifts and leave

Open Home and choose Shifts or Leave. Both screens use reports/me/ for personal information and the business date.

| Flow | API under /api/v1/ | Access and safeguards |
| --- | --- | --- |
| Shift search and roster | GET shifts/ and shifts/{id}/roster/ | shift.view |
| Create, edit or delete | POST shifts/, PATCH or DELETE shifts/{id}/ | shift.create. Delete appears only when assigned_count is zero. |
| Assign or remove | POST shifts/{id}/assign-employee/ or remove-employee/ | shift.assign. Employee search requires employee.view. Assignment can replace an entry on the same start date. Removal affects every date for the selected employee on that shift. |
| Requests and status filters | GET leaves/ | leave.view. Access follows the server's employee and manager scope. |
| Application | GET leaves/types/ and POST leaves/apply/ | leave.apply and linked employee. Half days use a single date. |
| Review | POST leaves/{id}/approve/ or reject/ | leave.approve or leave.reject on pending requests. Deploy the matching Django changes for concurrent decision protection. |

Use test/schedule_test.dart and the database-free Django tests in tests/test_mobile_leave.py. Approval changes attendance and balances. Use dedicated test data for end-to-end writes.

## Step 7 Finance

Home opens Finance. The selector lists only the sections available for the active business. Dates default to the business day returned by reports/me/. Amounts travel as decimal strings in the company currency.

| Section | API under /api/v1/ | Behavior |
| --- | --- | --- |
| Payroll | payroll/runs/ and detail calculate/, approve/, disburse/ | Create a draft and calculate separately. Review server totals and employees before approval. Record payment only after paying staff externally. |
| Payroll policy | payroll/runs/policy/ | The sample uses the website's 30000 gross, 30 days and 8 hours. Changes affect saved rules only after confirmation. |
| Payslips | payroll/payslips/ | payroll.view_own sees personal slips. payroll.view sees company slips. |
| Advances | advances/, advances/request/, detail approve/, reject/, disburse/ | Linked employees can request an advance. Managers with employee access and approval permission can grant an advance. |
| Cashbook | expenses/balance/ and expenses/transactions/ | Server balance, paginated entries and confirmed cash in or out. |

Use the matching Django changes to enforce transitions against the latest locked row. Test with mobile/test/finance_test.dart and backend/tests/test_mobile_finance.py. Both use simulated records. Verify complete write flows only in an isolated test tenant.

## Step 8 Reports and administration

Open Reports & administration on the company Home screen. Platform accounts have a separate Platform administration entry. Deploy the matching Django changes before using this build.

| Area | API under /api/v1/ | Access and behavior |
| --- | --- | --- |
| Company and payroll | reports/overview/ and reports/payroll/ | report.view, plus payroll.view for payroll |
| Attendance | reports/punches/, reports/attendance/ and reports/workforce/ | attendance.view_reports. The punch CSV uses the selected branch and dates and includes all matching pages. The date range is date-only and punch times come from the business timezone. |
| Bank data | reports/bank-details/ | employee.view_bank. Branch metadata loads first. Open the report explicitly and expand a record to see the account number. No bank export on the website or mobile. |
| Roles | auth/roles/, auth/roles/{id}/, auth/permissions/, auth/roles/create/ | role.view for browsing. Owners with role.create can review and submit custom roles. |
| Member permissions | auth/member-grants/ | Owners with role.assign review changes before saving a member's permission codes. |
| Billing | subscriptions/current/read-only/, subscriptions/plans/, subscriptions/invoices/read-only/ | subscription.view. The two new read-only endpoints avoid automatic creation of subscriptions and paid invoices on the legacy routes. |
| System check | health/ | Business owner with business.update, current session roles and permissions |
| Platform | businesses/, businesses/{id}/toggle-status/, subscriptions/platform-overview/ | Support gets tenant and workforce summaries only. Billing and super administrators can view platform revenue. IsSuperAdmin requires the Django superuser flag for status changes. Send expected_active after confirmation to reject stale toggles. |

Automated tests use simulated data in test/admin_test.dart and backend/tests/test_mobile_admin.py. Verify Android file saving and access with test accounts on a connected device before rollout. Never use a real tenant for a status-change test.


## Step 9 checks

Home puts attendance first, adapts the other shortcuts to the viewport and text scale, and offers a company switch shortcut for multiple memberships. A quick return to the foreground within 30 seconds skips redundant dashboard requests unless an earlier load failed. Manual refresh remains available. Late responses from a previous company or sign-in session are discarded.

The readiness tests exercise 320 × 640 at 150% text scale, 412 × 892 and a 1024 × 600 navigation rail. The delayed profile test switches tenants while the old request is pending. The full Flutter suite passed 51 tests. The mobile admin, attendance, finance, leave and notification scope suites passed 17 database-free backend tests.

On 14 December 2026 the ARM64 debug update installed on a Samsung SM-A266B running Android 17. The company picker and email sign-in fields opened. The PostgreSQL health endpoint was healthy and the company directory returned HTTP 200. Financial and administrative mutations were simulated. There is no integration_test directory in this checkout.

Release status remains pending. The signing preflight correctly rejected the missing android/key.properties. Flutter doctor reported missing Android command-line tools, unknown Android license status and an incomplete Windows Visual Studio installation. The Windows desktop toolchain is independent of the Android build. Check iOS on a Mac.

## Step 10 Signed-in device checks

On 14 December 2026 the Samsung SM-A266B ran the Step 9 ARM64 debug build over USB with the Django backend connected to PostgreSQL. After the user signed in, Home, personal attendance history, Shifts, Leave, Finance (Payslips), Notifications and Account opened. The login, profile, personal dashboard, attendance, shift, leave, payslip and notification endpoints returned HTTP 200. The device was returned to Home. No attendance, leave, payment, permission or notification changes were submitted.

The connected account did not expose People or Reports & administration. The separate test/workspace_navigation_test.dart widget test covers these shortcuts with a simulated account and checks that browsing uses only GET requests for the selected company and skips restricted bank reports. All 52 Flutter tests passed and static analysis found no issues. Live manager and platform flows, production signing and iOS remain unverified.

## Step 11 Render connection

The ARM64 profile APK uses config/render.json. On 14 December 2026 the Samsung SM-A266B displayed the company directory with tcp:8000 forwarding removed. The Render access log recorded a Dart request for the public company list with HTTP 200. The public health endpoint reported a connected PostgreSQL database. All 57 Flutter tests passed with the Render configuration and 17 local database-free Django tests passed.

Render was serving commit eec6854 at verification time. At that point the mobile API marker and pending backend changes were local. See Step 12 for the deployment. Unversioned sessions keep access to supported screens. Newer functionality including guarded punches, the team register, employee changes, approval actions, safe invoice reads and tenant controls depends on deploying the matching backend. Support administrators require the updated responses that exclude billing data. Restore the local debug build and USB mapping using the README to test the full development stack.

## Step 12 Production verification

On 15 December 2026 Render marked [backend commit 3c67c9b](https://github.com/sayja-yug/WorkPulse/commit/3c67c9b8058e900849ad2ea03355a005f53ccadd) live. The exact staged snapshot passed 17 database-free tests with production settings. The read-only PostgreSQL migration plan showed zero pending migrations for this revision. Unrelated local index migrations and frontend edits were excluded.

The public health endpoint reported healthy PostgreSQL. Both read-only billing routes, employee metadata and the attendance register required authentication. On the Samsung SM-A266B the existing profile build restored the session without USB forwarding and cleared its compatibility warning. Render logs confirmed HTTP 200 for the Flutter client's session, reports, notifications, employee directory, metadata and attendance register. The app returned to Home. No live punches, approvals, payments, role changes or tenant status changes were tested.

## Step 13 Isolated permission and workflow tests

On 15 December 2026 all 59 Flutter tests and 18 database-free Django tests passed. The Flutter suite checks that a delayed 401 cannot replay a leave approval after switching companies and that invoice history uses the read-only billing routes. Existing tests cover confirmed punches, employee edits and transfers, and approval decisions.

The Django test in backend/tests/test_mobile_access.py resolves 11 routes, supplies simulated membership and grants, and checks permission decisions before the handler runs. It covers personal and team punches, employee creation, editing, transfers and deactivation, leave approval and rejection, subscriptions and invoices. Database persistence and role assignments on a real test tenant remain unverified.

## Step 14 Android release

On 15 December 2026 the Render-configured universal APK passed Android signature verification and matched the new upload certificate. The non-debuggable WorkPulse release installed beside the Arboris Group profile build. The Samsung SM-A266B displayed the company picker and email sign-in without USB forwarding. Signed-in release flows and Play distribution remain untested.

APK SHA-256 `B362D1BD5BB5CD050FA0C36725ECA6E6FCEF09914C07AF90A99BAE6CF7225C34`

Signing certificate SHA-256 `D7FC35275E00A8CBAE40BF782947945711A90283E23461BEC8EFEE4FA644658B`

## Step 15 WorkPulse branding

All 59 Flutter tests passed and analysis was clean. The release matched the previous signing certificate and launched in the foreground on the Samsung SM-A266B. The 19 iOS icon sizes and RGB format were checked on Windows. iOS runtime verification requires Xcode.

APK SHA-256 `69DED053CF2CB16E640FE1DAB4F25476E5E7BD6B9C86125662D755127C30C135`

## Step 16 Dashboard

The signed release updated the Samsung SM-A266B in place. The phone showed My workday, Quick actions and Open attendance. The team dashboard was checked with simulated data. No attendance was submitted. All 60 Flutter tests passed and static analysis found no issues.

Run `flutter test tool/dashboard_preview.dart` from mobile to render the sample manager view to build/dashboard-preview.png.

APK SHA-256 `E1A0328A5CA9A2E46BFA9AE17ED8D6DE03F6D16AA69870FA5DF39E207658384E`

## Step 17 Personal attendance

The live clock uses device time in the company time zone. Open shifts show elapsed time since the recorded check-in. Completed shifts use the server's hours. The GPS label reads service and permission status. Coordinates require the user to attach a location in the punch dialog.

All 63 tests passed and Flutter analysis was clean. Run `flutter test tool/dashboard_preview.dart` for the simulated build/attendance-preview.png. The Samsung SM-A266B showed the check-in confirmation dialog over the attendance screen. No punch was submitted during verification. The underlying clock and GPS label were verified in the preview only.

APK SHA-256 `58E7EF77640173F218D6AAE3011E56E64B24505381EF86F9A67A65A2BB53A094`
