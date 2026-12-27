# WorkPulse loading performance

## Plan and implementation

1. Measure employee list queries using one and twenty employees with linked accounts, salaries and punches. The local SQLite baseline was 7 and 121 statements respectively, excluding authentication and pagination.
2. Keep workforce permissions and filters in Django. Use indexed employee/date lookups for the latest punch, fetch the current salary in the list statement, then fetch today's punches and branch roles in batches for the page. Both fixtures now use three statements. The dashboard computes active, present and leave counts together. Absence is the remainder because attendance is unique per employee per day.
3. Cancel superseded employee searches and wait 250 ms after typing. Use the last punch returned by the employee endpoint instead of fetching a separate attendance page. Branch changes no longer trigger another branch list and GPS request.
4. Cache only the data below. No database migrations or additional services are required.

## Request path and freshness

Browser → Vercel or Nginx → Django REST API → configured SQL database.

| Data | Cache location | Refresh rule |
| --- | --- | --- |
| Vite fingerprinted assets under /assets/ | Browser and HTTP caches | One year, immutable. Changed assets receive new URLs. Keep HTML outside this rule. |
| Branches, departments, designations and shifts on Employees, branches on Attendance | In-memory per tab, scoped to session and company | Reuse identical requests for 30 seconds. Clear on successful API writes, scope changes and cross-tab storage events. Failed requests are retried on next read. |
| Attendance, employee details, salary, payroll, permissions and report totals | No new response cache | Fetch from the API on each requested load. |

Another user's lookup changes can take up to 30 seconds to appear on a new read. Already open screens refresh on their next fetch. Django remains responsible for authorizing every API operation.

## Release verification

Deploy API and frontend together. Compare first visits after idle periods with repeat visits, using the same account, branch, filters and page size. Record browser time to first byte, time until rows display, and API p50 and p95 durations for employee lists, punches and attendance. Compare against the previous release. Check that changing company never shows previous lookup data and that a new punch appears after refresh.

If slow first requests dominate, measure server startup and database connection time separately. If steady-state SQL dominates, inspect PostgreSQL query plans on representative staging data before adding indexes. The local query budget measures round trips, not production latency.

Run the backend pytest suite with USE_SQLITE=True for isolated local testing. In frontend run node --test src/api/lookupCache.test.js and npm run build.
