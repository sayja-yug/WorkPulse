# Phase 4 — Caching Summary (`4.01`–`4.04`)

Phase 4 is **complete**. Zero database schema or data migrations were introduced.

## Task Breakdown

| Task | Deliverable | Key Files | Verification |
| --- | --- | --- | --- |
| **4.01** | Classified Phase 3 reads into safe candidates, deferred summary reads, and strict exclusions (payroll, bank/PII, credentials, settings, cashbook, live attendance) | [PHASE_4_CACHE_CLASSIFICATION.md](PHASE_4_CACHE_CLASSIFICATION.md) | Audited existing cache keys (`wp:public_businesses`, `user_perms:*`) |
| **4.02** | Tenant/scope-isolated cache helpers, loopback-only Redis test settings, and two-process shared Redis verification | `common/cache.py`, `config/settings/testing_redis.py`, `apps/accounts/services.py` | `test_shared_redis_cache.py` + `test_company_setup.py` (**8/8**); 6/6 cross-process hits with 0 SQL queries |
| **4.03** | Commit-safe invalidation (`transaction.on_commit`) across membership, role, branch, department, designation, shift, and business/settings writes + O(1) version tokens | `apps/accounts/signals.py`, `apps/businesses/views.py`, `common/cache.py` | `test_cache_invalidation.py` + related backend (**14/14**) & frontend `lookupCache.test.js` (**2/2**) |
| **4.04** | TTL expiry reload, per-key single-flight miss coalescing, thread-safe hit/miss/error metrics, and cooldown-based circuit-breaker recovery | `common/cache.py`, `tests/test_cache_recovery.py` | Full Phase 4 cache suite (**11/11**); 10 concurrent misses coalesced to 1 loader call (`hit_rate=0.9`) |

## Key Invariants

- Every tenant key starts with `wp:v1:{namespace}:b:{business_id}:...` and encodes exact access boundaries via `scope_fingerprint()`.
- No immortal (`timeout=None` or `<= 0`) cache entries are allowed.
- Superusers bypass shared permission cache.
- Invalidations run strictly inside `transaction.on_commit(...)` so rolled-back writes preserve valid entries.
- Outages trip a local fast-fail breaker (`RETRY_COOLDOWN_SECONDS=5.0`), fall open to PostgreSQL, and automatically half-open/recover once cooldown expires.
- Browser lookup cache (`frontend/src/api/lookupCache.js`) clears on successful non-GET writes, session switch, logout, and cross-tab `storage` events.
