import random
from datetime import date, timedelta

from django.conf import settings
from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.coding.models import BatchProblem, CodingSubmission, StudentProblemAssignment
from apps.coding.services import build_working_day_checker, validate_platform_url
from apps.organisations.models import Batch
from apps.students.models import StudentProfile

SUPPORTED_PLATFORMS = {
    "LEETCODE": CodingSubmission.Platform.LEETCODE,
    "LC": CodingSubmission.Platform.LEETCODE,
    "HACKERRANK": CodingSubmission.Platform.HACKERRANK,
    "HR": CodingSubmission.Platform.HACKERRANK,
}


def resolve_effective_timeline(
    batch: Batch, *, start_date: date | None = None, end_date: date | None = None
) -> tuple[date | None, date | None]:
    """Single shared effective start/end date calculation for preparation, activation, and assignments."""
    s_date = start_date or batch.actual_start_date or batch.planned_start_date
    if end_date is not None:
        e_date = end_date
    elif (
        start_date is not None
        and batch.timeline_mode == Batch.TimelineMode.TIMELINE_BASED
        and batch.duration_days
        and batch.duration_days >= 1
    ):
        e_date = start_date + timedelta(days=batch.duration_days - 1)
    else:
        e_date = batch.end_date
        if (
            s_date
            and not e_date
            and batch.timeline_mode == Batch.TimelineMode.TIMELINE_BASED
            and batch.duration_days
            and batch.duration_days >= 1
        ):
            e_date = s_date + timedelta(days=batch.duration_days - 1)
    return s_date, e_date


def compute_working_dates(batch: Batch, *, start_date: date | None = None, end_date: date | None = None) -> list[date]:
    s_date, e_date = resolve_effective_timeline(batch, start_date=start_date, end_date=end_date)
    if not s_date or not e_date or e_date < s_date:
        return []
    is_working = build_working_day_checker(batch)
    days = []
    cur = s_date
    while cur <= e_date:
        if is_working(cur):
            days.append(cur)
        cur += timedelta(days=1)
    return days


def calculate_batch_problem_requirements(
    batch: Batch,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict:
    """Compute required vs imported LeetCode & HackerRank problem counts for a Batch timeline."""
    pool_qs = BatchProblem.objects.filter(batch=batch, is_validated=True)
    imported_lc = pool_qs.filter(platform=CodingSubmission.Platform.LEETCODE).count()
    imported_hr = pool_qs.filter(platform=CodingSubmission.Platform.HACKERRANK).count()
    lc_per_day = settings.CODING_DAILY_LEETCODE_TARGET
    hr_per_day = settings.CODING_DAILY_HACKERRANK_TARGET

    if batch.timeline_mode == Batch.TimelineMode.MANUAL_CLOSING:
        total_imported = imported_lc + imported_hr
        shortages = []
        if total_imported == 0:
            shortages.append(
                "Question pool is empty. At least one coding problem must be imported before activating this manual-closing batch."
            )
        return {
            "working_days": 0,
            "daily_leetcode_target": lc_per_day,
            "daily_hackerrank_target": hr_per_day,
            "required_leetcode": 0,
            "required_hackerrank": 0,
            "total_required": 0,
            "imported_leetcode": imported_lc,
            "imported_hackerrank": imported_hr,
            "total_imported": total_imported,
            "is_ready": total_imported > 0,
            "shortages": shortages,
        }

    s_date, e_date = resolve_effective_timeline(batch, start_date=start_date, end_date=end_date)
    working_dates = compute_working_dates(batch, start_date=start_date, end_date=end_date)
    working_days = len(working_dates)
    req_lc = working_days * lc_per_day
    req_hr = working_days * hr_per_day

    shortages = []
    if working_days == 0:
        if batch.duration_days and not s_date:
            shortages.append(
                f"Opening date not configured yet ({batch.duration_days}-day duration). "
                "Select a Batch Opening Date to compute working-day targets."
            )
        elif s_date and e_date:
            shortages.append(
                f"Selected timeline ({s_date.isoformat()} to {e_date.isoformat()}) has 0 eligible working days under the batch's weekend/holiday schedule."
            )
        else:
            shortages.append("Batch timeline has 0 eligible working days.")
    if imported_lc < req_lc:
        shortages.append(f"LeetCode shortage: {imported_lc}/{req_lc} imported (need {req_lc - imported_lc} more).")
    if imported_hr < req_hr:
        shortages.append(f"HackerRank shortage: {imported_hr}/{req_hr} imported (need {req_hr - imported_hr} more).")

    return {
        "effective_start_date": s_date.isoformat() if s_date else None,
        "effective_end_date": e_date.isoformat() if e_date else None,
        "working_days": working_days,
        "daily_leetcode_target": lc_per_day,
        "daily_hackerrank_target": hr_per_day,
        "required_leetcode": req_lc,
        "required_hackerrank": req_hr,
        "total_required": req_lc + req_hr,
        "imported_leetcode": imported_lc,
        "imported_hackerrank": imported_hr,
        "total_imported": imported_lc + imported_hr,
        "is_ready": working_days > 0 and imported_lc >= req_lc and imported_hr >= req_hr,
        "shortages": shortages,
    }


def guess_problem_column_mapping(headers: list[str]) -> dict[str, str]:
    lowered = {h.strip().lower(): h for h in headers}
    mapping = {"platform": "", "problem_url": ""}
    for alias in ("platform", "source", "portal"):
        if alias in lowered:
            mapping["platform"] = lowered[alias]
            break
    for alias in ("problem link", "problem_link", "problem url", "problem_url", "link", "url"):
        if alias in lowered:
            mapping["problem_url"] = lowered[alias]
            break
    return mapping


def validate_problem_pool_rows(batch: Batch, rows: list[dict], column_mapping: dict[str, str]) -> dict:
    plat_col = (column_mapping.get("platform") or "").strip()
    url_col = (column_mapping.get("problem_url") or "").strip()
    if not plat_col or not url_col:
        raise ValidationError({"column_mapping": "Both Platform and Problem Link columns are required."})

    existing_urls = {
        (p, u.lower())
        for p, u in BatchProblem.objects.filter(batch=batch).values_list("platform", "problem_url")
    }
    seen_in_file: set[tuple[str, str]] = set()
    validated = []
    valid_count = 0
    duplicate_count = 0
    invalid_count = 0

    for idx, raw in enumerate(rows, start=2):
        raw_plat = str(raw.get(plat_col, "") or "").strip()
        raw_url = str(raw.get(url_col, "") or "").strip()
        if not raw_plat and not raw_url:
            continue

        plat_norm = SUPPORTED_PLATFORMS.get(raw_plat.upper())
        if not plat_norm:
            invalid_count += 1
            validated.append(
                {
                    "row_number": idx,
                    "platform": raw_plat,
                    "problem_url": raw_url,
                    "status": "INVALID",
                    "error_message": f"Unsupported platform '{raw_plat}'. Use LEETCODE or HACKERRANK.",
                }
            )
            continue

        if not raw_url:
            invalid_count += 1
            validated.append(
                {
                    "row_number": idx,
                    "platform": plat_norm,
                    "problem_url": "",
                    "status": "INVALID",
                    "error_message": "Problem Link cannot be blank.",
                }
            )
            continue

        try:
            clean_url = validate_platform_url(plat_norm, raw_url)
        except ValidationError as exc:
            invalid_count += 1
            msg = exc.detail.get("submission_url", "Invalid problem URL.") if isinstance(exc.detail, dict) else str(exc.detail)
            validated.append(
                {
                    "row_number": idx,
                    "platform": plat_norm,
                    "problem_url": raw_url,
                    "status": "INVALID",
                    "error_message": str(msg),
                }
            )
            continue

        key = (plat_norm, clean_url.lower())
        if key in existing_urls or key in seen_in_file:
            duplicate_count += 1
            validated.append(
                {
                    "row_number": idx,
                    "platform": plat_norm,
                    "problem_url": clean_url,
                    "status": "DUPLICATE",
                    "error_message": "Duplicate problem link for this platform in batch.",
                }
            )
            continue

        seen_in_file.add(key)
        valid_count += 1
        validated.append(
            {
                "row_number": idx,
                "platform": plat_norm,
                "problem_url": clean_url,
                "status": "VALID",
                "error_message": "",
            }
        )

    return {
        "rows": validated,
        "summary": {
            "total_rows": len(validated),
            "valid_rows": valid_count,
            "duplicate_rows": duplicate_count,
            "invalid_rows": invalid_count,
        },
    }


@transaction.atomic
def generate_student_assignments_for_batch(
    batch: Batch,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    students: list[StudentProfile] | None = None,
) -> int:
    """Persist deterministic randomized per-student 3 LC + 3 HR assignments per working day."""
    if batch.timeline_mode == Batch.TimelineMode.MANUAL_CLOSING and not (end_date or batch.end_date):
        return 0
    working_dates = compute_working_dates(batch, start_date=start_date, end_date=end_date)
    if not working_dates:
        raise ValidationError({"timeline": "Batch timeline has zero working days between start and end dates."})

    lc_per_day = settings.CODING_DAILY_LEETCODE_TARGET
    hr_per_day = settings.CODING_DAILY_HACKERRANK_TARGET
    req_lc = len(working_dates) * lc_per_day
    req_hr = len(working_dates) * hr_per_day

    lc_pool = list(BatchProblem.objects.filter(batch=batch, platform=CodingSubmission.Platform.LEETCODE, is_validated=True).order_by("id"))
    hr_pool = list(BatchProblem.objects.filter(batch=batch, platform=CodingSubmission.Platform.HACKERRANK, is_validated=True).order_by("id"))

    if len(lc_pool) < req_lc or len(hr_pool) < req_hr:
        raise ValidationError(
            {
                "problem_pool": (
                    f"Insufficient problem pool for activation. Need {req_lc} LeetCode (have {len(lc_pool)}) "
                    f"and {req_hr} HackerRank (have {len(hr_pool)})."
                )
            }
        )

    target_students = (
        students
        if students is not None
        else list(StudentProfile.objects.filter(batch=batch, user__is_active=True).order_by("registration_number"))
    )
    if not target_students:
        return 0

    existing_keys = set(
        StudentProblemAssignment.objects.filter(batch=batch, student__in=target_students).values_list(
            "student_id", "scheduled_date", "platform", "slot_number"
        )
    )

    to_create: list[StudentProblemAssignment] = []
    for s_idx, student in enumerate(target_students):
        for platform, pool, daily_count, req_total in (
            (CodingSubmission.Platform.LEETCODE, lc_pool, lc_per_day, req_lc),
            (CodingSubmission.Platform.HACKERRANK, hr_pool, hr_per_day, req_hr),
        ):
            # Fair offset rotation + deterministic per-student seeded shuffle
            rng = random.Random(f"{batch.id}:{student.id}:{platform}")
            shuffled = list(pool)
            rng.shuffle(shuffled)
            offset = (s_idx * daily_count) % len(shuffled)
            rotated = shuffled[offset:] + shuffled[:offset]
            selected = rotated[:req_total]

            cursor = 0
            for w_date in working_dates:
                for slot in range(1, daily_count + 1):
                    prob = selected[cursor]
                    cursor += 1
                    if (student.id, w_date, platform, slot) not in existing_keys:
                        to_create.append(
                            StudentProblemAssignment(
                                student=student,
                                batch=batch,
                                batch_problem=prob,
                                scheduled_date=w_date,
                                platform=platform,
                                slot_number=slot,
                            )
                        )

    if to_create:
        StudentProblemAssignment.objects.bulk_create(to_create, batch_size=500)
    return len(to_create)


def ensure_student_assignments_if_active_pool(student: StudentProfile) -> None:
    """If a student joins an active batch that uses a problem pool, persist their assignments."""
    batch = student.batch
    if batch.lifecycle_status == Batch.LifecycleStatus.ACTIVE and batch.end_date and batch.problem_pool.exists():
        if not student.problem_assignments.filter(batch=batch).exists():
            try:
                generate_student_assignments_for_batch(batch, students=[student])
            except ValidationError:
                pass
