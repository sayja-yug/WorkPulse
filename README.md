# WorkPulse - Workforce Management SaaS Platform

A production-grade multi-tenant workforce management, attendance, payroll, and business management SaaS application.

## Live Deployment

- **Frontend (Vercel):** https://work-pulse-psi.vercel.app
- **Backend API (Render):** https://workpulse-api-5jxb.onrender.com
- **Health Check:** `GET https://workpulse-api-5jxb.onrender.com/api/v1/health/`

## Features

- **Multi-Tenant Business Management** — Multiple businesses with branches, departments, and designations
- **Employee Management** — Employee lifecycle, protected documents, and history tracking
- **Attendance Management** — Manual, GPS, and selfie-based attendance with geofencing
- **Shift Management** — Fixed, rotational, night, and flexible shifts with roster management
- **Leave Management** — Configurable leave types, policies, balances, accrual, and approvals
- **Payroll Management** — Salary structures, batched payroll runs, locking, disbursement, and printable payslips
- **Advances & Loans** — Salary advances, employee loans, and repayment tracking
- **Expense & Cashbook** — Business expenses, cash transactions, reversals, and financial tracking
- **Reports & Analytics** — Bounded reports with streaming Excel/PDF export
- **Notifications & Monitoring** — Retry-safe in-app/email delivery, audit trail, and operational metrics
- **RBAC** — 11 predefined roles with dynamic permissions and custom roles
- **Web & Mobile** — Responsive React web app and Flutter mobile app

## Technology Stack

- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, React Router v6, TanStack Query, React Hook Form + Zod, Recharts
- **Backend:** Python 3.11+, Django 5.1, Django REST Framework, PostgreSQL, Redis, Celery, JWT (SimpleJWT), drf-spectacular (OpenAPI), Gunicorn, WhiteNoise
- **Mobile:** Flutter (`mobile/`)

## Quick Start (Local Development)

### Prerequisites
- Python 3.11+
- Node.js 18+
- PostgreSQL 15+ (or SQLite for isolated local tests with `USE_SQLITE=True`)
- Redis 7+ (optional for local dev; required for shared multi-process cache/Celery)

### Backend Setup
```bash
cd backend
python -m venv venv
venv\Scripts\activate          # Windows (source venv/bin/activate on Linux/Mac)
pip install -r requirements/development.txt
copy .env.example .env         # Configure local environment
python manage.py migrate
python manage.py runserver
```

> **Demo data:** `python manage.py seed_demo_data` is guarded by `common/command_guards.py` so it only runs in safe local environments (never production). See [docs/DEMO_ACCOUNTS.md](docs/DEMO_ACCOUNTS.md) for local credentials.

### Frontend Setup
```bash
cd frontend
npm install
copy .env.example .env.local   # Configure VITE_API_BASE_URL
npm run dev
```

### Repeatable Verification
```bash
cd backend
python run_regression.py       # Django checks, migration drift, OpenAPI, pytest, frontend typecheck/tests/build
```

## Project Structure
```text
WorkPulse/
├── backend/           # Django REST API, Celery tasks, PostgreSQL/Redis configs
├── frontend/          # React/TypeScript web application (Vercel)
├── mobile/            # Flutter mobile application
├── docs/              # Specs, architecture, deployment & Phase 1–8 reports
├── render.yaml        # Render Blueprint configuration
├── docker-compose.yml # Local development services
└── README.md
```

## Documentation

### Core Specs & Guides
- [Backend Roadmap (46/47 complete)](docs/BACKEND_ROADMAP.md)
- [Deployment Guide](docs/DEPLOYMENT.md)
- [System Requirements (SRS)](docs/SRS.md)
- [System Design](docs/SYSTEM_DESIGN.md)
- [Database Schema](docs/DATABASE_SCHEMA.md) & [ERD](docs/DATABASE_ERD.md)
- [RBAC Matrix](docs/RBAC_MATRIX.md)
- [API Documentation](docs/API_DOCUMENTATION.md)
- [Security Design](docs/SECURITY_DESIGN.md)
- [Design System](docs/DESIGN_SYSTEM.md)
- [Testing Plan](docs/TESTING_PLAN.md)
- [Company Accounts](docs/company-accounts.md) | [Monthly Finance](docs/MONTHLY_FINANCE.md) | [Loading Performance](docs/LOADING_PERFORMANCE.md)
- [Demo Accounts (Local Only)](docs/DEMO_ACCOUNTS.md)

### Phase Reports (1–8)
- [Phase 1 — Backend](docs/PHASE_1_BACKEND.md)
- [Phase 2 — API](docs/PHASE_2_API.md) | [Closing Audit](docs/PHASE_2_CLOSING_AUDIT.md)
- [Phase 3 — PG Baseline](docs/PHASE_3_PG_BASELINE.md) | [Index Eval](docs/PHASE_3_INDEX_EVAL.md) | [Connection Budget](docs/PHASE_3_CONNECTION_BUDGET.md)
- [Phase 4 — Cache Classification](docs/PHASE_4_CACHE_CLASSIFICATION.md) | [Caching](docs/PHASE_4_CACHING.md)
- [Phase 5 — Background Work](docs/PHASE_5_BACKGROUND_WORK.md)
- [Phase 6 — Security & Reliability](docs/PHASE_6_SECURITY_RELIABILITY.md)
- [Phase 7 — Scale & E2E](docs/PHASE_7_SCALE_E2E.md)
- [Phase 8 — Release & Monitoring](docs/PHASE_8_RELEASE_MONITORING.md)

## License
Proprietary - All rights reserved.
