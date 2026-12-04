# CSL Platform — Independent Engineering Audit Report (Preliminary Findings)

## 1. Baseline Verification Results (Pre-Remediation)
Executed before modifying any source files:
- `python manage.py check` — **Passed** (`0 issues`)
- `python manage.py makemigrations --check --dry-run` — **Passed** (`No changes detected`)
- `python manage.py test tests --verbosity=1` — **Passed** (`18 tests in 7.000s`, executed against SQLite; live PostgreSQL not executed due to missing local DB credentials in env)
- `npm test` (`vitest run`) — **Passed** (`5/5 tests`, API mocked)
- `npm run lint` (`oxlint`) — **Passed** (`0 errors`, `4 warnings`)
- `npm run build` (`tsc -b && vite build`) — **Passed**

---

## 2. Defects Discovered During Independent Code Review

### D-01 — Coding Review Endpoint Allows Decisions Without an Active Tutor Lock
- **Affected File**: `backend/apps/coding/views.py` (`TutorCodingReviewView`, lines 381–397)
- **Severity**: **Critical**
- **Defect**: `TutorCodingReviewView` only checks whether another tutor holds an unexpired lock. If `locked_by` is `None` or the lock has expired (`lock_expires_at <= now_utc`), any tutor can submit a review decision directly without holding a valid current lock.
- **Business Impact**: Concurrent review protection can be bypassed via direct API calls or stale browser tabs, allowing stale reviews after lock expiry or uncoordinated decisions.
- **Reproduction Scenario**: Tutor A's lock expires after 10 minutes (or no lock is acquired); Tutor A or Tutor B posts directly to `/api/tutor/coding/submissions/<id>/review/` and succeeds.
- **Proposed Correction**: Enforce inside `transaction.atomic()` + `select_for_update()` that `submission.locked_by_id == request.user.id`, `submission.lock_expires_at is not None`, and `submission.lock_expires_at > now_utc`. Return `409 Conflict` for missing or expired locks. Apply the same strict rule to `TutorTopicApprovalReviewView` and `TutorProjectReviewView`, and update the frontend review dialogs to acquire/release locks explicitly.
- **Regression Test Needed**: Tests for: (1) Tutor A acquires lock, (2) Tutor B cannot acquire active lock, (3) Tutor B cannot review without lock, (4) Tutor A reviews with valid lock, (5) expired lock is rejected, (6) duplicate review decision is rejected.

### D-02 — Password Setup & Reset Tokens Returned in API Responses & Silent Email Failures
- **Affected Files**: `backend/apps/accounts/views.py`, `backend/apps/accounts/utils.py`, `backend/apps/organisations/serializers.py`, `backend/apps/organisations/views.py`, `backend/apps/students/serializers.py`, `backend/apps/students/views.py`, `backend/apps/tutors/serializers.py`, `backend/apps/tutors/views.py`, `backend/apps/imports/views.py`, and frontend Superuser pages.
- **Severity**: **Critical (Security)**
- **Defect**: Account creation, `reset-password` endpoints, and `ImportConfirmView` return usable `setup_url` links containing raw one-time tokens in JSON responses. Furthermore, `send_mail(..., fail_silently=True)` masks SMTP delivery errors as success. Also, password changes/resets and account deactivations do not revoke existing refresh tokens (`OutstandingToken`).
- **Business Impact**: Exposes sensitive one-time authentication tokens in API payloads/browser memory/logs; hides real email delivery failures in production; leaves active refresh sessions alive after password reset or deactivation.
- **Reproduction Scenario**: Superuser calls `POST /api/admin/students/` or `POST /api/admin/imports/<id>/confirm/` with a broken SMTP config -> API returns `200/201` with usable `setup_url` tokens and no delivery failure signal.
- **Proposed Correction**: Strip `setup_url` and raw tokens from all serializers, `reset-password` responses, and `ImportConfirmView`. Send emails with `fail_silently=False`, surfacing explicit delivery errors/status on admin actions and logging errors on anonymous reset requests. Blacklist all `OutstandingToken` records for a user upon password change, admin password reset, or deactivation.
- **Regression Test Needed**: Assert `setup_url` / raw tokens never appear in account creation, reset, or import API responses; verify email failure handling; verify old refresh tokens are invalidated on password reset/deactivation.

### D-03 — Tutor Project Listing Scoped by Creator Instead of Shared Batch Assignment
- **Affected Files**: `backend/apps/projects/views.py` (`TutorProjectViewSet`, lines 39–40, 62–72, 116–130)
- **Severity**: **High**
- **Defect**: `TutorProjectViewSet.get_queryset()` filters solely by `created_by=self.request.user`. Co-tutors assigned to the same batch cannot view or manage the project definition, while a removed tutor retains access to projects they created.
- **Business Impact**: Violates shared tutor batch permissions and fails to revoke access cleanly upon tutor removal from a batch.
- **Reproduction Scenario**: Tutor 1 creates a project and assigns it to a student in Batch 1. Tutor 2 (assigned to Batch 1) calls `GET /api/tutor/projects/` and gets an empty list; Tutor 1 is removed from Batch 1 and still sees the project.
- **Proposed Correction**: Scope `TutorProjectViewSet` to projects assigned to `tutor_batches` OR unassigned projects created by `request.user`. Keep `created_by` immutable; enforce active batch assignment on project edits and assignments; deny access to assignments in batches the tutor no longer holds.
- **Regression Test Needed**: Co-tutor accesses shared batch project and reviews submissions; removed tutor loses access while creator attribution and review history remain intact.

### D-04 — Project Review Locking & Transition Guards
- **Affected Files**: `backend/apps/projects/views.py` (`TutorProjectReviewView`, `TutorProjectAcquireLockView`)
- **Severity**: **High**
- **Defect**: `TutorProjectReviewView` does not require an active, unexpired lock held by the reviewing tutor.
- **Business Impact**: Allows bypassing `UNDER_REVIEW` lock acquisition and allows stale decisions after lock expiry.
- **Reproduction Scenario**: Tutor posts directly to `/api/tutor/projects/submissions/<id>/review/` without calling `acquire-lock/`.
- **Proposed Correction**: Require valid unexpired lock owned by `request.user` in `TutorProjectReviewView` (and `TutorTopicApprovalReviewView`). Verify all status transitions inside atomic `select_for_update()`.
- **Regression Test Needed**: Full state-transition matrix + lock ownership/expiry/concurrency tests.

### D-05 — Import Confirmation Lacks Row/Job Concurrency Lock & Safe Interrupted-Job Retry
- **Affected Files**: `backend/apps/imports/views.py` (`ImportConfirmView`), `backend/apps/imports/models.py`
- **Severity**: **High**
- **Defect**: `ImportConfirmView` reads `ImportJob` without `select_for_update()`, lacks a `PROCESSING` status transition, and marks already-`CREATED` rows as `SKIPPED` if re-run after a partial interruption.
- **Business Impact**: Concurrent confirmation requests can race to create duplicate batches/accounts; retrying an interrupted import corrupts `CREATED` row statuses into `SKIPPED`.
- **Reproduction Scenario**: Two simultaneous `POST /api/admin/imports/<id>/confirm/` calls pass `job.status != VALIDATED`; or a job crashes mid-loop leaving some `CREATED` and some `VALID` rows.
- **Proposed Correction**: Atomically claim `ImportJob` (`VALIDATED -> PROCESSING`) via `select_for_update()`. On retry/resume of `PROCESSING` or `PARTIAL` (via explicit `retry` or idempotent handling), preserve `CREATED` rows as `CREATED` and only process remaining `VALID`/`FAILED` rows; never return setup tokens in response.
- **Regression Test Needed**: Concurrent/repeated confirmation rejection, interrupted job recovery preserving `CREATED` rows, partial retry, and no token leakage.

### D-06 — Historical Coding Target Snapshots Not Applied in Lifetime & Calendar Calculations
- **Affected Files**: `backend/apps/coding/services.py` (`get_student_lifetime_coding_stats`, `get_student_month_calendar`, `get_student_day_detail`), `backend/apps/coding/models.py`, `backend/apps/coding/serializers.py`
- **Severity**: **Medium-High**
- **Defect**: `get_student_lifetime_coding_stats` and `get_student_month_calendar` compute daily target using current `settings.CODING_DAILY_LEETCODE_TARGET + CODING_DAILY_HACKERRANK_TARGET` instead of historical `DailyCodingProgress` snapshots (and a dated target policy). Also `DailyCodingProgress` is only created when a student submits at least one slot, leaving zero-submission days without a snapshot if targets change later.
- **Business Impact**: Changing daily targets in the future would retroactively alter past missed-slot counts and calendar statuses.
- **Reproduction Scenario**: Student misses a working day when target is 3+3; admin later changes target to 2+2; past missed slots silently drop from 6 to 4.
- **Proposed Correction**: Introduce `CodingTargetPolicy(effective_from, required_leetcode, required_hackerrank)` (with `DailyCodingProgress` snapshot precedence) so every date resolves its exact historical target without retroactively altering past obligations.
- **Regression Test Needed**: Change target effective on a future date and verify historical missed/completed day metrics remain unchanged.

### D-07 — Course Locking Race Condition & Dead Queryset Branch
- **Affected Files**: `backend/apps/courses/views.py` (`_assert_course_editable`, `TutorCourseViewSet.get_queryset`, `assign_batch`)
- **Severity**: **Medium-High**
- **Defect**: `TutorCourseViewSet.get_queryset()` contains an `if False` branch hiding batch-assigned courses from co-tutors. Also `_assert_course_editable()` and `assign_batch()` do not lock the `Course` row with `select_for_update()` inside the transaction.
- **Business Impact**: Co-tutors cannot view/duplicate shared courses; concurrent edit + batch-assignment could race past the lock guard.
- **Proposed Correction**: Remove dead `if False` branch so co-tutors can view/duplicate courses assigned to their batches; acquire `Course.objects.select_for_update()` inside `@transaction.atomic` for all course/topic/subtopic mutations and `assign_batch`.
- **Regression Test Needed**: Test every course/topic/subtopic mutation route after assignment (PATCH, DELETE, POST topic, PATCH/DELETE topic, reorder topics, POST/PATCH/DELETE/reorder subtopics) plus concurrent assignment/edit lock check.

### D-08 — Missing Validation in Tutor Batch Assignment & N+1 Database Queries
- **Affected Files**: `backend/apps/tutors/views.py`, `backend/apps/analytics/views.py`, `backend/apps/coding/views.py`, `backend/apps/courses/views.py`, `backend/apps/students/views.py`
- **Severity**: **Medium**
- **Defect**:
  1. `TutorManagementViewSet.assign_batches` silently ignores invalid/inactive `batch_ids`.
  2. N+1 queries in `CollegeAdminStudentDetailView` (`p.submissions.count()` loop), `TutorBatchListView` (`working_schedules.order_by().first()` invalidating prefetch), `_calculate_student_course_stats` called in loops, and duplicate `CodingSubmission` lookup in `StudentCodingHistoryView` / `TutorCodingSubmissionListView`.
- **Proposed Correction**: Validate all `batch_ids` exist and are active; eliminate all N+1 queries via `annotate`/`prefetch_related` and batch-loaded maps.

### D-09 — Frontend Parity & Lock Workflow Integration Gaps
- **Affected Files**: `frontend/src/features/tutor/TutorCoursesPage.tsx`, `TutorProjectsPage.tsx`, `TutorBatchesPage.tsx`, `TutorDailyCodingPage.tsx`, `TutorReviewsPage.tsx`, `frontend/src/features/superuser/StudentsPage.tsx`, `TutorsPage.tsx`, `CollegeAdminsPage.tsx`, `StudentImportPage.tsx`
- **Severity**: **Medium**
- **Defect**:
  1. Frontend review dialogs do not automatically acquire/release review locks before submitting review decisions.
  2. Frontend displays `setup_url` modals (after removing tokens from API, these must display email invitation confirmation instead).
  3. Missing UI modals for: editing unlocked course/topic/subtopic & deleting/reordering subtopics; editing projects & assigning existing projects to additional students; configuring `BatchHolidayOverride`; viewing parsed `sample_rows` in Import Step 2.
- **Proposed Correction**: Implement full frontend-backend parity for all controls and integrate lock acquisition/release into review workflows.
