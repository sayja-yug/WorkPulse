# Phase 8 — Release and Monitoring (`8.01`, In Progress)

Tracks local release packaging rehearsal, backup/migration/rollback drills, operational monitoring, staging validation, and owner-approved production release.

## Completed Tasks

### 8.01 — Local Release Packaging Rehearsal
- **Python dependencies (`pip check`):** **No broken requirements found.**
- **Production startup check (`manage.py check --deploy` with `config.settings.production` & ephemeral strong keys, explicit hosts/CORS):** **`rc=0`**, **0 security/deploy errors** (only the 32 documented OpenAPI baseline warnings).
- **Static asset packaging (`collectstatic --no-input --clear` with `CompressedManifestStaticFilesStorage`):** **`rc=0`**, **154 static files copied, 444 post-processed**.
- **Deployment script hygiene:**
  - `backend/build.sh` runs `requirements/production.txt`, `collectstatic --no-input`, and `migrate --check` — **zero demo-data seeding**.
  - `backend/Dockerfile` uses `requirements/production.txt` and Gunicorn.
  - `render.yaml` specifies `DJANGO_SETTINGS_MODULE=config.settings.production`, `healthCheckPath=/api/v1/health/`, and `USE_SQLITE=False`.
- **Environment notes (honestly recorded):**
  - Docker CLI is **not installed** on this Windows host, so container image builds (`docker build`) could not be executed locally; run them in CI or on a Docker-enabled host before container deployment.
  - `frontend/Dockerfile` uses `npm install`; consider switching to `npm ci` once `package-lock.json` is verified in clean builds.
  - Replace the wildcard `https://*.vercel.app` in `render.yaml`'s `CORS_ALLOWED_ORIGINS` with the exact production frontend URL (per **6.02**) before Render release.

## Remaining Phase 8 Tasks

- **8.02:** Rehearse backup, migration and rollback locally.
- **8.03:** Prepare operational monitoring.
- **8.04:** Validate an authorized staging release.
- **8.05:** Perform an owner-approved production release.
