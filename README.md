# CSL Student Learning, Academic Progress & Tutor Management Platform

A full-stack academic progress, daily coding verification, curriculum approval, and project evaluation platform connecting **Superusers**, **Tutors**, **College Admins**, and **Students**.

## Technology Stack
- **Frontend**: React 19, TypeScript, Vite, Tailwind CSS v4, React Router, TanStack React Query, React Hook Form + Zod, Axios, Lucide Icons.
- **Backend**: Python 3.13, Django 5.0, Django REST Framework, SimpleJWT (in-memory access + `HttpOnly` rotating refresh cookie), `drf-spectacular` (OpenAPI/Swagger), `openpyxl`, PostgreSQL (`psycopg2-binary`).
- **Deployment**: Vercel (Frontend) · Render (Backend) · Managed PostgreSQL.

## Prerequisites
- Python 3.11+
- Node.js 20+ and npm
- PostgreSQL 15+ (running locally or managed instance)

## Local Setup

### 1. Environment Configuration
Copy `.env.example` to `backend/.env` and configure your database and secrets (never commit `.env` files):
```bash
cp .env.example backend/.env
```
For PostgreSQL locally, set:
```env
DATABASE_URL=postgresql://<db_user>:<db_password>@localhost:5432/csl_platform
DJANGO_DEBUG=True
```
*(For offline evaluation without PostgreSQL credentials, `USE_SQLITE_DEV=True` is supported in dev mode.)*

### 2. Backend Setup
```bash
cd backend
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```
The API will be available at `http://localhost:8000/api/` and OpenAPI Swagger documentation at `http://localhost:8000/api/docs/`.

### 3. Frontend Setup
```bash
cd frontend
npm install
npm run dev
```
The frontend runs on `http://localhost:5173` and proxies `/api` requests to `http://127.0.0.1:8000`.

## Running Automated Tests

### Backend Tests (RBAC, Coding Tracker, 45-Day Decay, Course Locking, Projects, CSV/XLSX Import, 18-Step E2E, Bulk Import Perf)
```bash
cd backend
python manage.py test tests --verbosity=2
```

### Frontend Tests, Typecheck & Build
```bash
cd frontend
npm test
npm run lint
npm run build
```

## Documentation
- [Architecture & Implementation Plan](docs/ARCHITECTURE_AND_PLAN.md)
- [Deployment, Database & Backup Guide](docs/DEPLOYMENT_AND_DB.md)
