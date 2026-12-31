"""Phase 7.06 repeatable full-stack regression runner.

Runs isolated local checks with zero deployment/remote DB access:
  1. Django system check
  2. Model/migration drift check (makemigrations --check --dry-run)
  3. OpenAPI schema validation (0 errors, warnings <= OPENAPI_WARNING_BASELINE)
  4. Backend pytest suite (isolated SQLite)
  5. Frontend TypeScript check
  6. Frontend unit tests (node --test)
  7. Frontend production build (vite build)

Usage:
    python backend/run_regression.py
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from time import perf_counter

BACKEND_DIR = Path(__file__).resolve().parent
REPO_ROOT = BACKEND_DIR.parent
FRONTEND_DIR = REPO_ROOT / 'frontend'
PY = sys.executable
NPM = shutil.which('npm.cmd') or shutil.which('npm') or 'npm'
NODE = shutil.which('node') or 'node'

# Baseline from Phase 2.24 (25 intentional legacy aliases, 6 enum disambiguations,
# 1 free-form settings body) plus bounded headroom for Phase 5/6 endpoints.
OPENAPI_WARNING_BASELINE = 36


def _run_step(name, cmd, cwd, env, check_openapi=False):
    print(f'\n=== {name} ===', flush=True)
    t0 = perf_counter()
    res = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    elapsed = perf_counter() - t0
    if res.stdout:
        print(res.stdout.rstrip())
    if res.stderr:
        print(res.stderr.rstrip(), file=sys.stderr)
    if res.returncode != 0:
        raise RuntimeError(f'{name} FAILED (exit {res.returncode}) after {elapsed:.1f}s')

    if check_openapi:
        combined = f'{res.stdout}\n{res.stderr}'
        err_m = re.search(r'Errors:\s+(\d+)', combined)
        warn_m = re.search(r'Warnings:\s+(\d+)', combined)
        errors = int(err_m.group(1)) if err_m else -1
        warnings = int(warn_m.group(1)) if warn_m else -1
        print(f'OpenAPI summary: errors={errors}, warnings={warnings} (baseline <= {OPENAPI_WARNING_BASELINE})')
        if errors != 0:
            raise RuntimeError(f'OpenAPI schema errors detected: {errors}')
        if warnings < 0 or warnings > OPENAPI_WARNING_BASELINE:
            raise RuntimeError(
                f'OpenAPI warning regression: {warnings} > baseline {OPENAPI_WARNING_BASELINE}'
            )
    print(f'--- {name} PASSED ({elapsed:.1f}s) ---', flush=True)
    return elapsed


def main():
    env = os.environ.copy()
    env['DJANGO_SETTINGS_MODULE'] = 'config.settings.testing'

    steps = [
        ('Django check', [PY, 'manage.py', 'check', '--settings=config.settings.testing'], BACKEND_DIR, False),
        ('Migration drift check', [PY, 'manage.py', 'makemigrations', '--check', '--dry-run', '--settings=config.settings.testing'], BACKEND_DIR, False),
        ('OpenAPI contract check', [PY, 'manage.py', 'spectacular', '--validate', '--file', os.devnull, '--settings=config.settings.testing'], BACKEND_DIR, True),
        ('Backend pytest suite', [PY, '-m', 'pytest', '-q'], BACKEND_DIR, False),
        ('Frontend typecheck', [NPM, 'run', 'typecheck'], FRONTEND_DIR, False),
        ('Frontend unit tests', [NODE, '--test', *sorted(str(p) for p in (FRONTEND_DIR / 'src' / 'api').glob('*.test.js'))], FRONTEND_DIR, False),
        ('Frontend production build', [NPM, 'run', 'build'], FRONTEND_DIR, False),
    ]

    timings = []
    for name, cmd, cwd, check_openapi in steps:
        timings.append((name, _run_step(name, cmd, cwd, env, check_openapi=check_openapi)))

    print('\n=== REGRESSION SUMMARY (ALL PASSED) ===')
    total = sum(t for _, t in timings)
    for name, t in timings:
        print(f'  PASS  {name:30s} {t:6.1f}s')
    print(f'  TOTAL {total:36.1f}s')


if __name__ == '__main__':
    main()
