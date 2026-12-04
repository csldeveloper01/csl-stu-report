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
- **Local Verification Note**: In the current development environment without PostgreSQL credentials in env, automated tests ran against SQLite (`USE_SQLITE_DEV=True` / Django test runner). Run `python manage.py migrate` and `python manage.py test tests` with `DATABASE_URL` pointing to PostgreSQL before production go-live.
