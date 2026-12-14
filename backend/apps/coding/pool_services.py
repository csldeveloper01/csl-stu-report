import random
from datetime import date, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.coding.models import BatchProblem, CodingSubmission, StudentProblemAssignment
from apps.coding.services import build_working_day_checker, validate_platform_url
from apps.organisations.lifecycle import get_batch_today, get_batch_zone
from apps.organisations.models import Batch
from apps.students.models import StudentProfile

SUPPORTED_PLATFORMS = {
    "LEETCODE": CodingSubmission.Platform.LEETCODE,
    "LC": CodingSubmission.Platform.LEETCODE,
    "HACKERRANK": CodingSubmission.Platform.HACKERRANK,
    "HR": CodingSubmission.Platform.HACKERRANK,
}


def compute_working_end_date(batch: Batch, start_date: date, target_working_days: int) -> date | None:
    """Walk forward across months/years until target_working_days eligible working days are reached."""
    if target_working_days < 1:
        return None
    is_working = build_working_day_checker(batch) if batch.pk else (lambda d: d.weekday() < 5)
    cur = start_date
    found = 0
    max_calendar_days = max(target_working_days * 14, 3650)
    for _ in range(max_calendar_days):
        if is_working(cur):
            found += 1
            if found == target_working_days:
                return cur
        cur += timedelta(days=1)
    return None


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
        e_date = compute_working_end_date(batch, start_date, batch.duration_days)
    else:
        e_date = batch.end_date
        if (
            s_date
            and not e_date
            and batch.timeline_mode == Batch.TimelineMode.TIMELINE_BASED
            and batch.duration_days
            and batch.duration_days >= 1
        ):
            e_date = compute_working_end_date(batch, s_date, batch.duration_days)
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
    now_utc=None,
) -> dict:
    """Compute dynamic required vs imported LeetCode & HackerRank problem counts for a Batch timeline."""
    pool_qs = BatchProblem.objects.filter(batch=batch, is_validated=True)
    imported_lc = pool_qs.filter(platform=CodingSubmission.Platform.LEETCODE).count()
    imported_hr = pool_qs.filter(platform=CodingSubmission.Platform.HACKERRANK).count()
    lc_per_day = settings.CODING_DAILY_LEETCODE_TARGET
    hr_per_day = settings.CODING_DAILY_HACKERRANK_TARGET

    if batch.timeline_mode == Batch.TimelineMode.MANUAL_CLOSING:
        total_imported = imported_lc + imported_hr
        return {
            "effective_start_date": batch.actual_start_date.isoformat() if batch.actual_start_date else None,
            "effective_end_date": None,
            "original_duration_days": 0,
            "working_days": 0,
            "elapsed_working_days": 0,
            "remaining_working_days": 0,
            "daily_leetcode_target": lc_per_day,
            "daily_hackerrank_target": hr_per_day,
            "required_leetcode": 0,
            "required_hackerrank": 0,
            "original_required_leetcode": 0,
            "original_required_hackerrank": 0,
            "total_required": 0,
            "imported_leetcode": imported_lc,
            "imported_hackerrank": imported_hr,
            "total_imported": total_imported,
            "is_pool_complete": total_imported > 0,
            "can_activate": True,
            "is_ready": True,
            "shortages": [],
        }

    s_date, e_date = resolve_effective_timeline(batch, start_date=start_date, end_date=end_date)
    working_dates = compute_working_dates(batch, start_date=start_date, end_date=end_date)
    working_days = len(working_dates)
    tz = get_batch_zone(batch)
    today_local = (now_utc or timezone.now()).astimezone(tz).date()

    if batch.lifecycle_status == Batch.LifecycleStatus.ACTIVE:
        elapsed_dates = [d for d in working_dates if d < today_local]
        remaining_dates = [d for d in working_dates if d >= today_local]
    else:
        elapsed_dates = []
        remaining_dates = list(working_dates)

    elapsed_days = len(elapsed_dates)
    remaining_days = len(remaining_dates)
    orig_req_lc = working_days * lc_per_day
    orig_req_hr = working_days * hr_per_day
    req_lc = remaining_days * lc_per_day
    req_hr = remaining_days * hr_per_day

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
        shortages.append(f"LeetCode pool pending: {imported_lc}/{req_lc} imported ({req_lc - imported_lc} remaining).")
    if imported_hr < req_hr:
        shortages.append(f"HackerRank pool pending: {imported_hr}/{req_hr} imported ({req_hr - imported_hr} remaining).")

    can_activate = working_days > 0
    is_pool_complete = can_activate and imported_lc >= req_lc and imported_hr >= req_hr

    return {
        "effective_start_date": s_date.isoformat() if s_date else None,
        "effective_end_date": e_date.isoformat() if e_date else None,
        "original_duration_days": batch.duration_days or working_days,
        "working_days": working_days,
        "elapsed_working_days": elapsed_days,
        "remaining_working_days": remaining_days,
        "daily_leetcode_target": lc_per_day,
        "daily_hackerrank_target": hr_per_day,
        "required_leetcode": req_lc,
        "required_hackerrank": req_hr,
        "original_required_leetcode": orig_req_lc,
        "original_required_hackerrank": orig_req_hr,
        "total_required": req_lc + req_hr,
        "imported_leetcode": imported_lc,
        "imported_hackerrank": imported_hr,
        "total_imported": imported_lc + imported_hr,
        "is_pool_complete": is_pool_complete,
        "can_activate": can_activate,
        "is_ready": can_activate,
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
    now_utc=None,
) -> int:
    """Persist deterministic randomized per-student assignments for available pools on today/future working days."""
    if batch.timeline_mode == Batch.TimelineMode.MANUAL_CLOSING and not (end_date or batch.end_date):
        return 0
    working_dates = compute_working_dates(batch, start_date=start_date, end_date=end_date)
    if not working_dates:
        return 0

    tz = get_batch_zone(batch)
    today_local = (now_utc or timezone.now()).astimezone(tz).date()
    eligible_dates = [d for d in working_dates if d >= today_local]
    if not eligible_dates:
        return 0

    lc_per_day = settings.CODING_DAILY_LEETCODE_TARGET
    hr_per_day = settings.CODING_DAILY_HACKERRANK_TARGET

    lc_pool = list(BatchProblem.objects.filter(batch=batch, platform=CodingSubmission.Platform.LEETCODE, is_validated=True).order_by("id"))
    hr_pool = list(BatchProblem.objects.filter(batch=batch, platform=CodingSubmission.Platform.HACKERRANK, is_validated=True).order_by("id"))

    if not lc_pool and not hr_pool:
        return 0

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
    existing_problem_ids_by_student: dict[tuple, set] = {}
    for sid, plat, pid in StudentProblemAssignment.objects.filter(
        batch=batch, student__in=target_students
    ).values_list("student_id", "platform", "batch_problem_id"):
        existing_problem_ids_by_student.setdefault((sid, plat), set()).add(pid)

    to_create: list[StudentProblemAssignment] = []
    for s_idx, student in enumerate(target_students):
        for platform, pool, daily_count in (
            (CodingSubmission.Platform.LEETCODE, lc_pool, lc_per_day),
            (CodingSubmission.Platform.HACKERRANK, hr_pool, hr_per_day),
        ):
            if not pool:
                continue
            used_ids = existing_problem_ids_by_student.get((student.id, platform), set())
            available_pool = [p for p in pool if p.id not in used_ids]
            if not available_pool:
                continue

            rng = random.Random(f"{batch.id}:{student.id}:{platform}")
            shuffled = list(available_pool)
            rng.shuffle(shuffled)
            offset = (s_idx * daily_count) % len(shuffled)
            rotated = shuffled[offset:] + shuffled[:offset]

            cursor = 0
            for w_date in eligible_dates:
                for slot in range(1, daily_count + 1):
                    if cursor >= len(rotated):
                        break
                    if (student.id, w_date, platform, slot) not in existing_keys:
                        prob = rotated[cursor]
                        cursor += 1
                        existing_keys.add((student.id, w_date, platform, slot))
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
                if cursor >= len(rotated):
                    break

    if to_create:
        StudentProblemAssignment.objects.bulk_create(to_create, batch_size=500, ignore_conflicts=True)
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
