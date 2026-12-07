# CSL Student Learning, Academic Progress & Tutor Management Platform
## Architecture & Implementation Plan

### 1. Existing Workspace Inspection Findings
- **Workspace Root**: `D:\WORKSPACE\CSL\CSL REPORT MANAGEMENT PLATFORM`
- **Existing Assets**:
  - `ELEMENTS/CSL -BOOK.png`: Open-book geometric amber/gold mark with deep blue `CSL` lettering.
  - `ELEMENTS/CSL-TYPOGRAPHY.png`: Full CSL ("CREATOR SPACE LAB") horizontal logo lockup.
- **Codebase State**: Greenfield project (no existing `backend/` or `frontend/` directories).
- **Local Runtime Environment**:
  - Python 3.13.5 with Django 5.0.14, DRF 3.17.1, SimpleJWT 5.5.1, psycopg2-binary 2.9.10, openpyxl 3.1.5, django-cors-headers, django-filter, whitenoise, gunicorn.
  - Node.js v24.9.0, npm 11.5.2.
  - PostgreSQL 18 (`postgresql-x64-18`) running locally on port `5433` with `scram-sha-256` auth.

---

### 2. System Architecture Overview

```text
csl-platform/
├── backend/
│   ├── config/               # settings (base/dev/prod), urls, wsgi, asgi, exceptions
│   ├── apps/
│   │   ├── accounts/         # Custom User, JWT cookie auth, setup/reset tokens, RBAC permissions
│   │   ├── audit/            # Immutable AuditLog model & service
│   │   ├── organisations/    # College, Department, Batch, CollegeAdminProfile, TutorBatchAssignment
│   │   ├── students/         # StudentProfile (permanent batch) & controlled batch correction
│   │   ├── tutors/           # Tutor dashboard & batch-scoped student views
│   │   ├── coding/           # BatchWorkingSchedule, DailyCodingProgress, CodingSubmission, CodingReviewHistory
│   │   ├── courses/          # Course, CourseTopic, CourseSubtopic, BatchCourseAssignment, StudentTopicProgress, TopicReviewHistory
│   │   ├── projects/         # Project, ProjectAssignment, ProjectSubmission, ProjectReviewHistory
│   │   ├── imports/          # Multi-stage CSV/XLSX ImportJob & ImportRow
│   │   └── analytics/        # Server-side DB-aggregated analytics & CSV/JSON exports
│   ├── requirements.txt
│   └── manage.py
├── frontend/
│   ├── public/assets/        # Copied CSL-BOOK.png & CSL-TYPOGRAPHY.png
│   ├── src/
│   │   ├── api/              # Axios/fetch client with silent HttpOnly refresh queue & typed modules
│   │   ├── components/       # Monochromatic book/card CSL UI primitives
│   │   ├── features/         # Role-scoped portals (auth, superuser, tutor, college-admin, student)
│   │   ├── hooks/            # Auth, debounce, pagination hooks
│   │   └── routes/           # Protected role-guarded React Router v7 routes
│   ├── package.json
│   └── vite.config.ts
├── docs/
│   ├── ARCHITECTURE_AND_PLAN.md
│   └── DEPLOYMENT_AND_DB.md
├── .env.example
└── README.md
```

---

### 3. Entity Relationship & Integrity Design

1. **Accounts (`accounts.User`)**:
   - `id` (UUID PK), `email` (unique, nullable for `STUDENT` accounts; enforced non-null for staff via DB constraint `chk_staff_requires_email`), `full_name`, `role` (`SUPERUSER`, `TUTOR`, `COLLEGE_ADMIN`, `STUDENT`), `is_active`, `is_staff`, `must_change_password`, `created_at`, `updated_at`.
   - Students log in exclusively with `registration_number` + `password`; staff log in with `email` + `password`. New student accounts receive an Argon2-hashed deterministic initial password (`Last 4 chars of RegNo + "-" + First 3 letters of Full Name`) with `must_change_password = True`.
   - `PasswordSetupToken`: hashed token (`sha256`), `user`, `expires_at`, `used_at`, `purpose` (`SETUP`, `RESET`). No plaintext passwords are ever stored or logged in audit trails. Single-student creation returns `generated_initial_password` strictly once on `201 Created`; bulk imports never return plaintext passwords.
   - `rls.py` + `ActiveUserJWTAuthentication` + `0005_postgresql_rls`: binds and resets PostgreSQL `app.current_*` session settings per HTTP request alongside PostgreSQL `ENABLE`/`FORCE ROW LEVEL SECURITY` policies.
2. **Organisations**:
   - `College`: `id` (UUID), `name`, `code` (unique uppercase), `is_active`, `created_at`, `updated_at`.
   - `Department`: `id` (UUID), `college` (`PROTECT`), `name`, `code`, `is_active`, `created_at`, `updated_at`. Unique `(college, code)`. College immutable once any batch/record exists.
   - `Batch`: `id` (UUID), `department` (`PROTECT`), `name`, `code` (backend-generated immutable unique code), `timezone` (default `Asia/Kolkata`), `is_active`, `created_at`, `updated_at`.
   - `CollegeAdminProfile`: `user` (OneToOne `PROTECT`), `college` (`PROTECT`), `created_at`, `updated_at`. Strictly one college per College Admin.
   - `TutorBatchAssignment`: `tutor` (`PROTECT`), `batch` (`PROTECT`), `is_active`, `assigned_by` (`PROTECT`), `assigned_at`, `removed_at`. Unique `(tutor, batch)`.
3. **Students**:
   - `StudentProfile`: `user` (OneToOne `PROTECT`), `batch` (`PROTECT`), `registration_number` (unique uppercase), `created_at`, `updated_at`. Permanent batch allocation; changes only via audited administrative correction endpoint.
4. **Daily Coding**:
   - `PlatformConfig` / settings defaults: `LEETCODE=3`, `HACKERRANK=3` (total 6).
   - `BatchWorkingSchedule`: `batch` (`PROTECT`), `effective_from` (date), `saturday_working` (bool), `sunday_working` (bool), `created_by`, `created_at`. Unique `(batch, effective_from)`.
   - `BatchHolidayOverride`: `batch` (`PROTECT`), `date`, `is_working` (bool), `reason`, `created_by`. Unique `(batch, date)`.
   - `DailyCodingProgress`: `student` (`PROTECT`), `batch` (`PROTECT`), `date`, `required_leetcode`, `required_hackerrank` (persists historical daily targets). Unique `(student, date)`.
   - `CodingSubmission`: `id` (UUID), `student` (`PROTECT`), `batch` (`PROTECT`), `date`, `platform` (`LEETCODE`/`HACKERRANK`), `slot_number` (1..3), `submission_url`, `submitted_at`, `status` (`PENDING_REVIEW`, `VERIFIED`, `CHANGES_REQUESTED`), `verified_by` (nullable `PROTECT`), `verified_at` (nullable), `tutor_feedback`, `locked_by` (nullable), `locked_at` (nullable), `lock_expires_at` (nullable), `version`. Unique `(student, date, platform, slot_number)`.
   - `CodingReviewHistory`: `submission` (`PROTECT`), `event_type` (`SUBMITTED`, `RESUBMITTED`, `VERIFIED`, `CHANGES_REQUESTED`), `actor` (`PROTECT`), `submission_url`, `feedback`, `created_at`.
   - **Dynamic Status Rules**:
     - `NOT_SUBMITTED`, `MISSED` (past working day > 11:59 PM batch TZ with no submission, starting from student enrollment date), `DECAYED` (computed dynamically from `verified_at + 45 days <= now`, preserving lifetime verified count and DB `VERIFIED` status).
5. **Courses**:
   - `Course`: `id` (UUID), `title`, `description`, `learning_objectives`, `created_by` (`PROTECT`), `created_at`, `updated_at`.
   - `CourseTopic`: `id` (UUID), `course` (`CASCADE` only when course unlocked; `BatchCourseAssignment` uses `PROTECT`), `title`, `description`, `learning_content`, `order_index`.
   - `CourseSubtopic`: `id` (UUID), `topic` (`CASCADE`), `title`, `content`, `order_index`.
   - `BatchCourseAssignment`: `id` (UUID), `course` (`PROTECT`), `batch` (`PROTECT`), `assigned_by` (`PROTECT`), `assigned_at`, `is_active`. Unique `(course, batch)`.
   - **Locking Rule**: Existence of any `BatchCourseAssignment` locks `Course`, `CourseTopic`, and `CourseSubtopic` against all edits/deletes/reorders via backend guard; tutors can duplicate locked courses into new editable courses.
   - `StudentTopicProgress`: `student` (`PROTECT`), `assignment` (`PROTECT`), `topic` (`PROTECT`), `status` (`NOT_STARTED`, `PENDING_APPROVAL`, `CHANGES_REQUESTED`, `COMPLETED`), `student_notes`, `submitted_at`, `reviewed_by`, `reviewed_at`, `tutor_feedback`, `locked_by`, `lock_expires_at`. Unique `(student, assignment, topic)`.
   - `TopicReviewHistory`: immutable history log.
6. **Projects**:
   - `Project`: `id` (UUID), `title`, `description`, `instructions`, `reference_url`, `due_date`, `created_by` (`PROTECT`), `created_at`, `updated_at`.
   - `ProjectAssignment`: `id` (UUID), `project` (`PROTECT`), `student` (`PROTECT`), `batch` (`PROTECT`), `assigned_by` (`PROTECT`), `assigned_at`, `status` (`ASSIGNED`, `SUBMITTED`, `UNDER_REVIEW`, `CHANGES_REQUESTED`, `RESUBMITTED`, `APPROVED`). Unique `(project, student)`.
   - `ProjectSubmission`: `id` (UUID), `assignment` (`PROTECT`), `attempt_number`, `github_url`, `live_url`, `description`, `attachment` (validated file), `submitted_at`, `status` (`SUBMITTED`, `UNDER_REVIEW`, `CHANGES_REQUESTED`, `APPROVED`), `reviewed_by`, `reviewed_at`, `tutor_feedback`, `locked_by`, `lock_expires_at`. Unique `(assignment, attempt_number)`.
   - `ProjectReviewHistory`: immutable transition log.
7. **Imports & Audit**:
   - `ImportJob`: `id` (UUID), `uploaded_by` (`PROTECT`), `original_filename`, `file_type` (`CSV`/`XLSX`), `detected_encoding`, `detected_delimiter`, `available_sheets`, `selected_sheet`, `headers`, `column_mapping`, `college`, `department`, `batch`, `new_batch_name`, `status` (`PARSED`, `VALIDATED`, `COMPLETED`, `PARTIAL`, `FAILED`), `total_rows`, `valid_rows`, `created_count`, `failed_count`, `skipped_count`, `created_at`, `completed_at`.
   - `ImportRow`: `job`, `row_number`, `raw_data`, `full_name`, `registration_number`, `email`, `status` (`VALID`, `INVALID`, `DUPLICATE`, `CREATED`, `SKIPPED`, `FAILED`), `error_message`, `created_student`.
   - `AuditLog`: `id` (UUID), `actor` (nullable `SET_NULL`), `actor_email`, `actor_role`, `action`, `target_type`, `target_id`, `college_id`, `batch_id`, `before_data`, `after_data`, `request_id`, `ip_address`, `created_at`.

---

### 4. Role & Permission Enforcement Matrix
| Capability | Superuser | Tutor | College Admin | Student |
|---|---|---|---|---|
| Colleges / Departments / Batches CRUD | Yes | No (read assigned) | No (read own college) | No (read own) |
| Student / Tutor / CollegeAdmin Accounts & Import | Yes | No | No | No |
| Tutor-Batch Assignment | Yes | No | No | No |
| Courses CRUD / Assign / Topic Approve | No | Yes (assigned batches) | No (read-only analytics) | View & Request Completion |
| Projects CRUD / Assign / Review | No | Yes (assigned batches) | No (read-only analytics) | View & Submit/Resubmit |
| Coding Verify / Working-Day Schedule | No | Yes (assigned batches) | No (read-only analytics) | Submit & View Own |
| College Analytics & Exportable Reports | No | Batch-scoped | Yes (own college only) | Personal analytics |

---

### 5. Phased Execution Plan
1. **Phase 1 & 2**: Workspace inspection & architecture plan (this document).
2. **Phase 3**: Backend foundation (`accounts`, `audit`, `organisations`, `students`, JWT HttpOnly cookies, DRF OpenAPI schema via `drf-spectacular`).
3. **Phase 4 & 5**: Backend academic & admin modules (`imports`, `coding`, `courses`, `projects`, `tutors`, `analytics`) with atomic transaction locks, 45-day decay, working-day rules, and audit logging.
4. **Phase 6**: Comprehensive Django automated tests covering permissions, college/batch isolation, concurrency locks, decay, missed days, course locking, CSV/XLSX import, and full E2E API workflows.
5. **Phase 7**: Frontend setup (Vite + React 19 + TypeScript + Tailwind v4 + React Query + React Hook Form + Zod + Lucide + CSL branding assets & monochromatic book/card UI components).
6. **Phase 8**: Implement all 4 role portals (Superuser, Tutor, College Admin, Student), auth & password setup/reset pages, and frontend Vitest/RTL tests.
7. **Phase 9**: Full integration verification, live backend+frontend verification, load/performance benchmark script, README & deployment docs.
