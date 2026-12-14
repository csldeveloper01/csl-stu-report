import calendar
from datetime import date, timedelta
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.coding.models import (
    BatchHolidayOverride,
    BatchWorkingSchedule,
    CodingSubmission,
    CodingTargetPolicy,
    DailyCodingProgress,
    StudentProblemAssignment,
)
from apps.organisations.lifecycle import ensure_batch_current_lifecycle
from apps.organisations.models import Batch
from apps.students.models import StudentProfile

PLATFORM_DOMAINS = {
    CodingSubmission.Platform.LEETCODE: {"leetcode.com", "www.leetcode.com"},
    CodingSubmission.Platform.HACKERRANK: {"hackerrank.com", "www.hackerrank.com"},
}


def validate_platform_url(platform: str, url: str) -> str:
    """Validate that the submitted solution URL belongs to the selected platform."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValidationError({"submission_url": "Submission URL must start with https:// or http://."})
    host = (parsed.netloc or "").lower().split(":")[0]
    allowed = PLATFORM_DOMAINS.get(platform)
    if not allowed or host not in allowed:
        platform_label = "leetcode.com" if platform == CodingSubmission.Platform.LEETCODE else "hackerrank.com"
        raise ValidationError({"submission_url": f"URL must be a valid {platform_label} link."})
    if not parsed.path or parsed.path == "/":
        raise ValidationError({"submission_url": "Please provide the full link to your problem or submission."})
    return url.strip()


def get_batch_timezone(batch: Batch) -> ZoneInfo:
    try:
        return ZoneInfo(batch.timezone or settings.DEFAULT_ORG_TIMEZONE)
    except Exception:
        return ZoneInfo(settings.DEFAULT_ORG_TIMEZONE)


def get_batch_local_today(batch: Batch, now_utc=None) -> date:
    now_utc = now_utc or timezone.now()
    return now_utc.astimezone(get_batch_timezone(batch)).date()


def build_working_day_checker(batch: Batch):
    """Preload schedules and holiday overrides for O(1) working-day checks over date ranges."""
    schedules = list(BatchWorkingSchedule.objects.filter(batch=batch).order_by("-effective_from"))
    overrides = {o.date: o.is_working for o in BatchHolidayOverride.objects.filter(batch=batch)}

    def is_working(target_date: date) -> bool:
        if target_date in overrides:
            return overrides[target_date]
        weekday = target_date.weekday()
        if weekday < 5:
            return True
        active_schedule = None
        for sched in schedules:
            if sched.effective_from <= target_date:
                active_schedule = sched
                break
        if active_schedule is None:
            return False
        return active_schedule.saturday_working if weekday == 5 else active_schedule.sunday_working

    return is_working


def resolve_daily_targets_for_date(
    target_date: date,
    *,
    progress_by_date: dict[date, DailyCodingProgress] | None = None,
    policies: list[CodingTargetPolicy] | None = None,
) -> tuple[int, int]:
    """Resolve (required_leetcode, required_hackerrank) preserving historical snapshots/policies."""
    if progress_by_date and target_date in progress_by_date:
        snap = progress_by_date[target_date]
        return snap.required_leetcode, snap.required_hackerrank

    if policies is None:
        policies = list(CodingTargetPolicy.objects.order_by("-effective_from"))

    for pol in policies:
        if pol.effective_from <= target_date:
            return pol.required_leetcode, pol.required_hackerrank

    return settings.CODING_DAILY_LEETCODE_TARGET, settings.CODING_DAILY_HACKERRANK_TARGET


def compute_effective_slot_state(
    *,
    submission: CodingSubmission | None,
    target_date: date,
    today_local: date,
    student_start_date: date,
    is_working: bool,
    now_utc,
    has_assignment: bool = True,
):
    decay_days = settings.CODING_DECAY_DAYS
    if submission is not None:
        is_decayed = False
        expires_at = None
        if submission.status == CodingSubmission.Status.VERIFIED and submission.verified_at:
            expires_at = submission.verified_at + timedelta(days=decay_days)
            is_decayed = now_utc >= expires_at
            effective_status = "DECAYED" if is_decayed else CodingSubmission.Status.VERIFIED
        else:
            effective_status = submission.status
        return {
            "id": str(submission.id),
            "raw_status": submission.status,
            "effective_status": effective_status,
            "is_decayed": is_decayed,
            "submission_url": submission.submission_url,
            "submitted_at": submission.submitted_at,
            "verified_at": submission.verified_at,
            "expires_at": expires_at,
            "verified_by_name": submission.verified_by.full_name if submission.verified_by else None,
            "tutor_feedback": submission.tutor_feedback,
            "locked_by_id": str(submission.locked_by_id) if submission.locked_by_id else None,
            "locked_by_name": submission.locked_by.full_name if submission.locked_by else None,
            "lock_expires_at": submission.lock_expires_at,
        }

    if not is_working:
        eff = "NON_WORKING"
    elif target_date < student_start_date:
        eff = "NON_APPLICABLE"
    elif not has_assignment:
        eff = "NOT_ASSIGNED"
    elif target_date < today_local:
        eff = "MISSED"
    else:
        eff = "NOT_SUBMITTED"

    return {
        "id": None,
        "raw_status": None,
        "effective_status": eff,
        "is_decayed": False,
        "submission_url": "",
        "submitted_at": None,
        "verified_at": None,
        "expires_at": None,
        "verified_by_name": None,
        "tutor_feedback": "",
        "locked_by_id": None,
        "locked_by_name": None,
        "lock_expires_at": None,
    }


def get_student_day_detail(student: StudentProfile, target_date: date, now_utc=None) -> dict:
    """Build complete six-slot daily coding breakdown and metrics for a student on target_date."""
    now_utc = now_utc or timezone.now()
    batch = ensure_batch_current_lifecycle(student.batch, now_utc=now_utc)
    tz = get_batch_timezone(batch)
    today_local = now_utc.astimezone(tz).date()
    student_start_date = batch.actual_start_date or student.created_at.astimezone(tz).date()
    is_working_fn = build_working_day_checker(batch)
    is_working = is_working_fn(target_date)

    submissions = list(
        CodingSubmission.objects.filter(student=student, date=target_date)
        .select_related("verified_by", "locked_by")
    )
    sub_map = {(s.platform, s.slot_number): s for s in submissions}
    assign_map = {
        (a.platform, a.slot_number): a
        for a in StudentProblemAssignment.objects.filter(
            student=student, batch=batch, scheduled_date=target_date
        ).select_related("batch_problem")
    }

    progress = DailyCodingProgress.objects.filter(student=student, date=target_date).first()
    progress_map = {target_date: progress} if progress else {}
    base_lc, base_hr = resolve_daily_targets_for_date(target_date, progress_by_date=progress_map)
    within_batch_window = True
    if batch.actual_start_date and target_date < batch.actual_start_date:
        within_batch_window = False
    if batch.end_date and target_date > batch.end_date:
        within_batch_window = False
    batch_is_active = batch.lifecycle_status == Batch.LifecycleStatus.ACTIVE
    is_applicable = (batch_is_active and within_batch_window and target_date >= student_start_date) or bool(submissions)
    assigned_lc = sum(1 for (p, _) in assign_map if p == CodingSubmission.Platform.LEETCODE)
    assigned_hr = sum(1 for (p, _) in assign_map if p == CodingSubmission.Platform.HACKERRANK)
    sub_lc_count = sum(1 for (p, _) in sub_map if p == CodingSubmission.Platform.LEETCODE)
    sub_hr_count = sum(1 for (p, _) in sub_map if p == CodingSubmission.Platform.HACKERRANK)
    req_lc = max(assigned_lc, sub_lc_count) if (is_working and is_applicable) else 0
    req_hr = max(assigned_hr, sub_hr_count) if (is_working and is_applicable) else 0

    slots = []
    counts = {
        "LEETCODE": {"required": req_lc, "submitted": 0, "verified": 0, "active_verified": 0, "decayed": 0, "pending": 0, "changes_requested": 0, "missed": 0},
        "HACKERRANK": {"required": req_hr, "submitted": 0, "verified": 0, "active_verified": 0, "decayed": 0, "pending": 0, "changes_requested": 0, "missed": 0},
    }

    for platform, max_slots in [
        (CodingSubmission.Platform.LEETCODE, base_lc),
        (CodingSubmission.Platform.HACKERRANK, base_hr),
    ]:
        for slot_num in range(1, max_slots + 1):
            sub = sub_map.get((platform, slot_num))
            assigned = assign_map.get((platform, slot_num))
            slot_info = compute_effective_slot_state(
                submission=sub,
                target_date=target_date,
                today_local=today_local,
                student_start_date=student_start_date,
                is_working=is_working and is_applicable,
                now_utc=now_utc,
                has_assignment=(assigned is not None),
            )
            slot_info["platform"] = platform
            slot_info["slot_number"] = slot_num
            slot_info["assigned_problem_label"] = f"Problem {slot_num}"
            slot_info["student_assignment_id"] = str(assigned.id) if assigned else None
            slot_info["assigned_problem_url"] = assigned.batch_problem.problem_url if assigned else None
            slots.append(slot_info)

            c = counts[platform]
            if sub is not None:
                c["submitted"] += 1
                if sub.status == CodingSubmission.Status.VERIFIED:
                    c["verified"] += 1
                    if slot_info["is_decayed"]:
                        c["decayed"] += 1
                    else:
                        c["active_verified"] += 1
                elif sub.status == CodingSubmission.Status.PENDING_REVIEW:
                    c["pending"] += 1
                elif sub.status == CodingSubmission.Status.CHANGES_REQUESTED:
                    c["changes_requested"] += 1
            elif slot_info["effective_status"] == "MISSED":
                c["missed"] += 1

    for platform in ("LEETCODE", "HACKERRANK"):
        c = counts[platform]
        c["remaining"] = max(0, c["required"] - c["verified"])

    total_required = counts["LEETCODE"]["required"] + counts["HACKERRANK"]["required"]
    total_submitted = counts["LEETCODE"]["submitted"] + counts["HACKERRANK"]["submitted"]
    total_verified = counts["LEETCODE"]["verified"] + counts["HACKERRANK"]["verified"]
    total_active_verified = counts["LEETCODE"]["active_verified"] + counts["HACKERRANK"]["active_verified"]
    total_decayed = counts["LEETCODE"]["decayed"] + counts["HACKERRANK"]["decayed"]
    total_pending = counts["LEETCODE"]["pending"] + counts["HACKERRANK"]["pending"]
    total_changes = counts["LEETCODE"]["changes_requested"] + counts["HACKERRANK"]["changes_requested"]
    total_missed = counts["LEETCODE"]["missed"] + counts["HACKERRANK"]["missed"]

    return {
        "date": target_date.isoformat(),
        "timezone": str(tz),
        "today_local": today_local.isoformat(),
        "batch_lifecycle_status": batch.lifecycle_status,
        "is_working_day": is_working,
        "is_future": target_date > today_local,
        "can_submit": batch_is_active and within_batch_window and target_date <= today_local and is_working,
        "leetcode": counts["LEETCODE"],
        "hackerrank": counts["HACKERRANK"],
        "totals": {
            "required": total_required,
            "submitted": total_submitted,
            "verified": total_verified,
            "active_verified": total_active_verified,
            "decayed": total_decayed,
            "pending": total_pending,
            "changes_requested": total_changes,
            "missed": total_missed,
            "remaining": max(0, total_required - total_verified),
        },
        "slots": slots,
    }


def get_student_lifetime_coding_stats(student: StudentProfile, now_utc=None) -> dict:
    """Compute lifetime, currently active (within 45 days), decayed, pending, missed, and assigned-pool metrics."""
    now_utc = now_utc or timezone.now()
    batch = ensure_batch_current_lifecycle(student.batch, now_utc=now_utc)
    decay_cutoff = now_utc - timedelta(days=settings.CODING_DECAY_DAYS)
    qs = CodingSubmission.objects.filter(student=student)

    lifetime_verified = qs.filter(status=CodingSubmission.Status.VERIFIED).count()
    active_verified = qs.filter(status=CodingSubmission.Status.VERIFIED, verified_at__gt=decay_cutoff).count()
    decayed_verified = qs.filter(status=CodingSubmission.Status.VERIFIED, verified_at__lte=decay_cutoff).count()
    pending_review = qs.filter(status=CodingSubmission.Status.PENDING_REVIEW).count()
    changes_requested = qs.filter(status=CodingSubmission.Status.CHANGES_REQUESTED).count()

    lc_completed = qs.filter(platform=CodingSubmission.Platform.LEETCODE, status=CodingSubmission.Status.VERIFIED).count()
    hr_completed = qs.filter(platform=CodingSubmission.Platform.HACKERRANK, status=CodingSubmission.Status.VERIFIED).count()

    assign_qs = StudentProblemAssignment.objects.filter(student=student, batch=batch)
    lc_assigned = assign_qs.filter(platform=CodingSubmission.Platform.LEETCODE).count()
    hr_assigned = assign_qs.filter(platform=CodingSubmission.Platform.HACKERRANK).count()
    total_assigned = lc_assigned + hr_assigned

    # Calculate missed working days within active batch window up to yesterday
    tz = get_batch_timezone(batch)
    today_local = now_utc.astimezone(tz).date()
    start_date = batch.actual_start_date or student.created_at.astimezone(tz).date()
    end_bound = min(today_local, batch.end_date + timedelta(days=1)) if batch.end_date else today_local
    is_working_fn = build_working_day_checker(batch)
    policies = list(CodingTargetPolicy.objects.order_by("-effective_from"))
    progress_by_date = {
        p.date: p
        for p in DailyCodingProgress.objects.filter(student=student, date__gte=start_date, date__lt=end_bound)
    }

    subs_by_date_platform: dict[tuple[date, str], int] = {}
    for sub_date, platform in qs.filter(date__gte=start_date, date__lt=end_bound).values_list("date", "platform"):
        key = (sub_date, platform)
        subs_by_date_platform[key] = subs_by_date_platform.get(key, 0) + 1

    assigned_by_date_platform: dict[tuple[date, str], int] = {}
    for sched_date, platform in StudentProblemAssignment.objects.filter(
        student=student, batch=batch, scheduled_date__gte=start_date, scheduled_date__lt=end_bound
    ).values_list("scheduled_date", "platform"):
        key = (sched_date, platform)
        assigned_by_date_platform[key] = assigned_by_date_platform.get(key, 0) + 1

    missed_slots = 0
    missed_days = 0
    if batch.lifecycle_status in (Batch.LifecycleStatus.ACTIVE, Batch.LifecycleStatus.COMPLETED):
        cur = start_date
        while cur < end_bound:
            if is_working_fn(cur):
                req_lc = assigned_by_date_platform.get((cur, CodingSubmission.Platform.LEETCODE), 0)
                req_hr = assigned_by_date_platform.get((cur, CodingSubmission.Platform.HACKERRANK), 0)
                if req_lc > 0 or req_hr > 0:
                    sub_lc = min(req_lc, subs_by_date_platform.get((cur, CodingSubmission.Platform.LEETCODE), 0))
                    sub_hr = min(req_hr, subs_by_date_platform.get((cur, CodingSubmission.Platform.HACKERRANK), 0))
                    day_missed = (req_lc - sub_lc) + (req_hr - sub_hr)
                    if day_missed > 0:
                        missed_slots += day_missed
                        if (sub_lc + sub_hr) == 0:
                            missed_days += 1
            cur += timedelta(days=1)

    return {
        "lifetime_verified": lifetime_verified,
        "active_verified": active_verified,
        "decayed_verified": decayed_verified,
        "pending_review": pending_review,
        "changes_requested": changes_requested,
        "missed_slots": missed_slots,
        "missed_days": missed_days,
        "decay_window_days": settings.CODING_DECAY_DAYS,
        "has_assigned_pool": total_assigned > 0,
        "total_assigned": total_assigned,
        "total_completed": lifetime_verified,
        "leetcode_assigned": lc_assigned,
        "leetcode_completed": lc_completed,
        "hackerrank_assigned": hr_assigned,
        "hackerrank_completed": hr_completed,
        "overall_completion_percentage": round((lifetime_verified / total_assigned) * 100, 1) if total_assigned > 0 else 0.0,
    }


def get_student_month_calendar(student: StudentProfile, year: int, month: int, now_utc=None) -> dict:
    """Generate day-by-day calendar representation derived from actual records, snapshots, and schedules."""
    now_utc = now_utc or timezone.now()
    tz = get_batch_timezone(student.batch)
    today_local = now_utc.astimezone(tz).date()
    student_start_date = student.created_at.astimezone(tz).date()
    is_working_fn = build_working_day_checker(student.batch)

    _, last_day = calendar.monthrange(year, month)
    start_d = date(year, month, 1)
    end_d = date(year, month, last_day)

    policies = list(CodingTargetPolicy.objects.order_by("-effective_from"))
    progress_by_date = {
        p.date: p for p in DailyCodingProgress.objects.filter(student=student, date__gte=start_d, date__lte=end_d)
    }

    subs = CodingSubmission.objects.filter(student=student, date__gte=start_d, date__lte=end_d)
    subs_by_date = {}
    decay_cutoff = now_utc - timedelta(days=settings.CODING_DECAY_DAYS)
    for s in subs:
        subs_by_date.setdefault(s.date, []).append(s)

    assigned_by_date_plat: dict[tuple[date, str], int] = {}
    for sched_date, plat in StudentProblemAssignment.objects.filter(
        student=student, batch=student.batch, scheduled_date__gte=start_d, scheduled_date__lte=end_d
    ).values_list("scheduled_date", "platform"):
        assigned_by_date_plat[(sched_date, plat)] = assigned_by_date_plat.get((sched_date, plat), 0) + 1

    days = []
    for day_num in range(1, last_day + 1):
        d = date(year, month, day_num)
        is_working = is_working_fn(d)
        req_lc = assigned_by_date_plat.get((d, CodingSubmission.Platform.LEETCODE), 0)
        req_hr = assigned_by_date_plat.get((d, CodingSubmission.Platform.HACKERRANK), 0)
        daily_target = req_lc + req_hr

        day_subs = subs_by_date.get(d, [])
        verified_count = sum(1 for s in day_subs if s.status == CodingSubmission.Status.VERIFIED)
        active_verified_count = sum(
            1
            for s in day_subs
            if s.status == CodingSubmission.Status.VERIFIED and s.verified_at and s.verified_at > decay_cutoff
        )
        decayed_count = verified_count - active_verified_count
        pending_count = sum(1 for s in day_subs if s.status == CodingSubmission.Status.PENDING_REVIEW)
        changes_count = sum(1 for s in day_subs if s.status == CodingSubmission.Status.CHANGES_REQUESTED)
        submitted_count = len(day_subs)

        if not is_working and submitted_count == 0:
            summary_status = "NON_WORKING"
            missed_count = 0
        elif d > today_local:
            summary_status = "FUTURE"
            missed_count = 0
        elif d < student_start_date and submitted_count == 0:
            summary_status = "NON_APPLICABLE"
            missed_count = 0
        elif daily_target == 0 and submitted_count == 0:
            summary_status = "NOT_ASSIGNED"
            missed_count = 0
        else:
            is_past = d < today_local
            lc_subs = min(
                req_lc,
                sum(1 for s in day_subs if s.platform == CodingSubmission.Platform.LEETCODE),
            )
            hr_subs = min(
                req_hr,
                sum(1 for s in day_subs if s.platform == CodingSubmission.Platform.HACKERRANK),
            )
            missed_count = ((req_lc - lc_subs) + (req_hr - hr_subs)) if (is_past and is_working) else 0
            if verified_count >= daily_target and daily_target > 0:
                summary_status = "COMPLETED"
            elif changes_count > 0:
                summary_status = "CHANGES_REQUESTED"
            elif is_past and missed_count == daily_target and daily_target > 0:
                summary_status = "MISSED"
            elif is_past and missed_count > 0:
                summary_status = "PARTIAL_MISSED"
            elif pending_count > 0 or verified_count > 0:
                summary_status = "IN_PROGRESS"
            else:
                summary_status = "OPEN"

        is_applicable_day = d >= student_start_date or submitted_count > 0
        days.append(
            {
                "date": d.isoformat(),
                "is_working_day": is_working,
                "is_today": d == today_local,
                "is_future": d > today_local,
                "summary_status": summary_status,
                "required": daily_target if (is_working and is_applicable_day) else 0,
                "submitted": submitted_count,
                "verified": verified_count,
                "active_verified": active_verified_count,
                "decayed": decayed_count,
                "pending": pending_count,
                "changes_requested": changes_count,
                "missed": missed_count,
            }
        )

    return {
        "year": year,
        "month": month,
        "timezone": str(tz),
        "today_local": today_local.isoformat(),
        "days": days,
    }
