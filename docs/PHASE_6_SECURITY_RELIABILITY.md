# Phase 6 — Security and Reliability (`6.01`, In Progress)

Tracks role/tenant access verification, safe startup config, auth controls across workers, document/GPS/selfie evidence protection, audit trails, and destructive command guards.

## Completed Tasks

### 6.01 — Role and Tenant Access Matrix
- Added `backend/tests/test_role_tenant_matrix.py` exercising all 7 personas (**Owner, HR Manager, Accountant, Branch Manager, Supervisor, Employee, Platform Superadmin**) plus anonymous callers and cross-company `X-Business-ID` switches across:
  - Employees directory, self profile, peer profile isolation
  - Excel exports (`export-excel/`, `private, no-store`)
  - Private employee documents (`documents/`, `BANK_STATEMENT` gating on `employee.view_bank`, branch scoping)
  - Payroll runs & payslips, monthly ledger, audit logs, owner-only company settings, and platform controls (`toggle-status`, `/api/v1/health/workers/`)
- **Real bug found & fixed:** `EmployeeDocumentViewSet.get_serializer()` in `apps/employees/views.py` raised a **500 `AttributeError`** on `GET /api/v1/employees/documents/` (`ListSerializer` has no `.fields`). Fixed to unwrap `getattr(serializer, 'child', serializer)`, added `.order_by('-created_at', 'pk')`, and added `PrivateListMixin` (`Cache-Control: private, no-store`).
- **Verified:** **33/33** passing (`test_role_tenant_matrix.py`, `test_workforce_api.py`).

## Remaining Phase 6 Tasks

- **6.02:** Enforce safe configuration and secret handling.
- **6.03:** Verify authentication controls across processes.
- **6.04:** Protect documents, GPS and selfie evidence.
- **6.05:** Complete the audit trail.
- **6.06:** Guard destructive and setup commands.
