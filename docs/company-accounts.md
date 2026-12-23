# Company accounts

## Design and rollout

1. Back up the Render PostgreSQL database and verify the archive before resetting any data. Keep credentials and the archive outside the repository.
2. Require an authenticated, active owner membership in the selected company for provisioning. Never infer ownership from a permission grant or platform status. Retire public registration. Require the same owner check for invitations and employee login provisioning.
3. Add case-insensitive email uniqueness and one employee record per linked login per company. Keep existing UUID keys, membership and role tables. Check for conflicts before applying constraints.
4. Put Create account in the website settings. The owner picks a role, an active branch and either an existing employee or a new employee. Use the existing role editor for custom permission sets. Keep the owner signed in.
5. Test with mock browser responses and rolled-back PostgreSQL transactions. Publish, verify anonymous registration is blocked, then reset only the approved data. Check owner login, the empty employee list and the public company directory.

## Data and access

| Record | Rule |
| --- | --- |
| User | Unique normalized email, hashed password, no staff or platform privileges |
| BusinessMembership | One row per user and company. The initial owner alone has is_owner set. |
| UserRole | One initial assignment in the same company. Keep branch scope for branch staff. |
| Role | Active company roles or delegable system roles only. Never offer platform roles or owner. |
| Employee | Link an explicitly selected active employee or create one with a generated employee code and joining date. |

GET /api/v1/auth/register/ returns the current owner's available roles, branches and unlinked employees. POST validates the selected company again, locks the membership and target employee, checks the permitted role and branch, then writes the account, membership, assignment and profile in one transaction. A failure rolls back every write. Never return credentials, switch sessions, or replace another user's password.

For the pilot, use an owner-chosen unique password and share it privately. The owner may add people later. System roles are templates and do not create user accounts. Track the Render database expiry separately from the pilot end date and arrange continued hosting before expiry.
