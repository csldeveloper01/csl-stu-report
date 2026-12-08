# Deployment, Database & Backup Guide

## 1. Production Architecture
- **Frontend (Vercel)**: React 19 + TypeScript + Vite SPA (`frontend/vercel.json` handles client-side route rewrites).
- **Backend (Render)**: Django 5 + DRF + Gunicorn + WhiteNoise (`backend/build.sh` & `render.yaml`).
- **Database (Managed PostgreSQL)**: Connected via `DATABASE_URL` with `conn_max_age=600`, `conn_health_checks=True`, and a 15-second statement timeout.

## 2. Production Environment Variables

### Backend (Render)
- `DJANGO_SECRET_KEY`: High-entropy random secret.
- `DJANGO_DEBUG`: `False`
- `DJANGO_ALLOWED_HOSTS`: `<your-render-service>.onrender.com`
- `DATABASE_URL`: Managed PostgreSQL connection URI (`postgresql://...`).
- `CORS_ALLOWED_ORIGINS`: `https://<your-vercel-domain>.vercel.app`
- `CSRF_TRUSTED_ORIGINS`: `https://<your-vercel-domain>.vercel.app`
- `FRONTEND_BASE_URL`: `https://<your-vercel-domain>.vercel.app`
- `JWT_COOKIE_SECURE`: `True`
- `JWT_COOKIE_SAMESITE`: `None` (required when Vercel and Render are on different origins; if both share a custom domain under the same root site, `Lax` is preferred).
- `EMAIL_BACKEND` & SMTP settings (`EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`).

### Frontend (Vercel)
- `VITE_API_BASE_URL`: `https://<your-render-service>.onrender.com/api`

## 3. Database Migration & Backup Guidance
- Always run `python manage.py makemigrations --check --dry-run` in CI before deploying.
- Run `python manage.py migrate` during the Render build/release phase (`backend/build.sh`).
- **Backups**: Enable automated daily snapshots on Managed PostgreSQL. Before major schema migrations, take a logical snapshot:
  ```bash
  pg_dump --format=custom --no-owner --dbname="$DATABASE_URL" --file="csl_backup_$(date +%Y%m%d_%H%M%S).dump"
  ```
- **Restore**:
  ```bash
  pg_restore --clean --if-exists --no-owner --dbname="$DATABASE_URL" csl_backup_YYYYMMDD_HHMMSS.dump
  ```

## 4. Known Scope & Environment Notes
- **Cross-origin Refresh Cookie**: Because access tokens stay in memory and refresh tokens use `HttpOnly` cookies, browsers require HTTPS (`JWT_COOKIE_SECURE=True`, `JWT_COOKIE_SAMESITE=None`) when Vercel and Render sit on separate domains, or a custom domain proxy on Vercel (`/api/*` -> Render).
- **Email Delivery**: Local development defaults to Django's console email backend. For convenience in offline/dev setups, the Superuser account creation and password reset endpoints also return the one-time setup link (never a plaintext password).
- **Local Verification Note**: In the current development environment without PostgreSQL credentials or local `psql` access, automated tests ran against SQLite (`USE_SQLITE_DEV=True`). Run `python manage.py migrate` against PostgreSQL before production go-live so `accounts.0004` (`chk_staff_requires_email`) and `accounts.0005_postgresql_rls` (`ENABLE ROW LEVEL SECURITY` / `FORCE ROW LEVEL SECURITY`) are active on your PostgreSQL database.

---

## PostgreSQL Row-Level Security (RLS) & Non-Owner App Role Setup

Migration `backend/apps/accounts/migrations/0005_postgresql_rls.py` automatically creates and enables PostgreSQL RLS policies (`ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`) on:
- `students_studentprofile`
- `coding_codingsubmission`, `coding_dailycodingprogress`
- `courses_batchcourseassignment`, `courses_studenttopicprogress`, `courses_studentcoursecompletion`, `courses_batchtopiccompletion`
- `projects_projectbatchassignment`, `projects_projectassignment`, `projects_projectsubmission`

On every HTTP request, `RLSContextMiddleware` clears all `app.current_*` session settings before and after the request (`clear_rls_context()`), and `ActiveUserJWTAuthentication` / `LoginView` / `RefreshTokenView` bind trusted DB-derived settings (`app.current_user_id`, `app.current_role`, `app.current_college_id`, `app.current_batch_id`, `app.current_student_id`) using parameterized `set_config(..., %s, false)`.

### Recommended Non-Superuser Production Database Role

While `FORCE ROW LEVEL SECURITY` restricts table owners as well as normal roles, PostgreSQL `SUPERUSER` and `BYPASSRLS` roles always bypass RLS. For defense-in-depth in production (when the hosting provider permits creating dedicated roles):

```sql
-- Run as DB admin during initial provisioning:
CREATE ROLE csl_app_user WITH LOGIN PASSWORD '<STRONG_GENERATED_PASSWORD>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
GRANT CONNECT ON DATABASE <db_name> TO csl_app_user;
GRANT USAGE ON SCHEMA public TO csl_app_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO csl_app_user;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO csl_app_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO csl_app_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO csl_app_user;
```

- Use the schema owner / migration role exclusively for `python manage.py migrate`, and set `DATABASE_URL` in the running web service to `csl_app_user`.
- If a managed serverless PostgreSQL provider (e.g., Neon default project role) uses transaction/connection pooling with owner privileges or restricts `CREATE ROLE` permissions, `FORCE ROW LEVEL SECURITY` still enforces policies against the owner role unless `BYPASSRLS` / `SUPERUSER` is set on that role, and `RLSContextMiddleware` explicitly resets all `app.current_*` GUCs on every request enter and exit.
- Background CLI / management commands executed outside HTTP requests should explicitly enter `with rls_context(role="SYSTEM"):` if they query RLS-protected tables directly on PostgreSQL.

---

## 5. Batch Lifecycle, Problem Pools, Attendance & Assessments (2026 Redesign)

### Migration Order
All migrations are dependency-ordered and safe for zero-downtime rollout:
1. `organisations.0002_batch_activated_at_batch_activated_by_and_more` & `organisations.0003_sync_existing_batch_lifecycle` (adds `lifecycle_status`, timeline dates, and safely backfills existing batches).
2. `accounts.0006_notification` (persistent in-app notifications for tutors and superusers).
3. `coding.0005_problempoolimportjob_batchproblem_and_more` (problem pool import jobs, `BatchProblem`, `StudentProblemAssignment`, and nullable `student_assignment` FK on `CodingSubmission`).
4. `attendance.0001_initial` (`AttendanceSession`, `StudentAttendance` with unique constraints).
5. `assessments.0001_initial` (`Assessment`, `AssessmentResult`, `AssessmentResultHistory`).
6. `accounts.0007_postgresql_rls_new_tables` (enables & forces PostgreSQL RLS on all 8 new tables).

### Scheduled Batch Completion Job
Configure a daily Render Cron Job (e.g., every hour or daily at `00:05 UTC`) running:
```bash
cd backend && python manage.py complete_expired_batches
```
This command is idempotent and transitions any `ACTIVE` batch whose `end_date` has passed in its local batch timezone to `COMPLETED`. Dashboard and batch views also perform opportunistic expiration checks.

### Production Smoke-Test Checklist
1. Superuser creates a batch via Wizard -> verify `INACTIVE` status and tutor `PROBLEM_IMPORT_REQUIRED` notification.
2. Tutor imports LeetCode + HackerRank CSV/XLSX pool -> verify `BATCH_READY_FOR_ACTIVATION` notification to Superuser.
3. Superuser activates batch with `actual_start_date` -> verify `ACTIVE` status and deterministic `StudentProblemAssignment` generation.
4. Tutor marks Morning (`08:30+`) / Afternoon (`12:00+`) attendance, confirms absentees, and verifies permanent session lock + `.xlsx` 8-column export.
5. Tutor creates an assessment, imports CSV/XLSX marks, edits a score, and verifies immutable `AssessmentResultHistory` + Student & College Admin read views.

### Rollback Guidance
- If an application rollback is needed before schema revert, keep the additive migrations applied (all new columns/FKs are nullable or defaulted) and redeploy the previous release tag, or run `python manage.py migrate <app> <previous_migration>` after restoring from the pre-deploy `pg_dump` snapshot.
