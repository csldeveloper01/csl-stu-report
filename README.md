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

## Authentication & Student Security Model

- **Role-Aware Authentication (`/api/auth/login/`)**:
  - **Students**: Log in strictly with **Registration Number + Password** (`login_type: "STUDENT"`). Email and mobile number are optional for student accounts (`User.email` is nullable for students, while staff remain constrained by `chk_staff_requires_email`). Student logins via email are rejected, and non-existent registration numbers do not leak enumeration hints.
  - **Staff (Superuser, Tutor, College Admin)**: Log in strictly with **Email + Password** (`login_type: "STAFF"`).
- **Initial Student Passwords & Mandatory Password Change**:
  - New student accounts (single creation and bulk CSV/XLSX import) automatically receive an Argon2-hashed initial password matching:
    `Last 4 chars of normalized Registration Number + "-" + First 3 alphabetic letters of Full Name` (e.g., `26CS1048` + `Arun Kumar` -> `1048-Aru`).
  - Newly created students have `must_change_password = True`; operational routes deny access (`403`) until `/api/auth/change-password/` completes, which revokes prior refresh tokens and rotates credentials cleanly.
  - Plaintext passwords are never persisted or written to audit logs. Single-student creation returns `generated_initial_password` strictly once in the `201 Created` response; bulk CSV/XLSX imports never expose generated passwords in API responses.
- **PostgreSQL Row-Level Security (RLS) & RBAC**:
  - Every API endpoint enforces strict role permissions, queryset scoping, object-level ownership checks, active/non-suspended JWT re-validation (`ActiveUserJWTAuthentication`), and `read_only_fields` mass-assignment protections.
  - Migration `accounts.0005_postgresql_rls` enables and forces PostgreSQL RLS policies across student, coding, course, and project tables scoped by parameterized `app.current_*` session settings managed and reset per HTTP request by `RLSContextMiddleware`.

## Running Automated Tests

### Backend Tests (RBAC, Coding Tracker, 45-Day Decay, Course Locking, Projects, CSV/XLSX Import, Batch Lifecycle, Attendance, Assessments, E2E)
```bash
cd backend
python manage.py test tests --verbosity=2
```

### Batch Lifecycle Scheduler
```bash
cd backend
python manage.py complete_expired_batches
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
