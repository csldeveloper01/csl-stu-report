import io
from datetime import date, time, timedelta
from decimal import Decimal

import openpyxl
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.attendance.models import AttendanceScheduleConfig, AttendanceSession, StudentAttendance
from apps.audit.services import log_audit
from apps.coding.services import build_working_day_checker
from apps.organisations.lifecycle import (
    assert_batch_allows_academic_activity,
    ensure_batch_current_lifecycle,
    get_batch_today,
    get_batch_zone,
)
from apps.organisations.models import Batch
from apps.students.models import StudentProfile

MORNING_OPEN_TIME = time(8, 30)
MORNING_CLOSE_TIME = time(12, 0)
AFTERNOON_OPEN_TIME = time(13, 0)
AFTERNOON_CLOSE_TIME = time(18, 0)


def get_session_availability(batch: Batch, target_date: date, now_utc=None) -> dict:
    """Compute backend-authoritative Morning and Afternoon session availability."""
    now_utc = now_utc or timezone.now()
    batch = ensure_batch_current_lifecycle(batch, now_utc=now_utc)
    tz = get_batch_zone(batch)
    now_local = now_utc.astimezone(tz)
    today_local = now_local.date()
    local_time = now_local.time()
    schedule = AttendanceScheduleConfig.get_solo()

    is_working = build_working_day_checker(batch)(target_date)
    within_timeline = True
    if batch.actual_start_date and target_date < batch.actual_start_date:
        within_timeline = False
    if batch.end_date and target_date > batch.end_date:
        within_timeline = False

    sessions = {
        s.session_type: s
        for s in AttendanceSession.objects.filter(batch=batch, date=target_date).select_related("submitted_by")
    }

    def _session_state(session_type: str, open_time: time, close_time: time) -> dict:
        existing = sessions.get(session_type)
        if existing is not None:
            return {
                "session_type": session_type,
                "is_submitted": True,
                "is_locked": True,
                "can_submit": False,
                "open_time": open_time.strftime("%H:%M"),
                "close_time": close_time.strftime("%H:%M"),
                "reason": f"{session_type.title()} attendance was already submitted and locked.",
                "submitted_by_name": existing.submitted_by.full_name,
                "submitted_at": existing.submitted_at,
                "present_count": existing.present_count,
                "absent_count": existing.absent_count,
                "total_students": existing.total_students,
                "without_laptop_count": existing.without_laptop_count,
            }
        if batch.lifecycle_status != Batch.LifecycleStatus.ACTIVE:
            return {
                "session_type": session_type,
                "is_submitted": False,
                "is_locked": False,
                "can_submit": False,
                "reason": f"Batch is {batch.lifecycle_status}.",
            }
        if not within_timeline:
            return {
                "session_type": session_type,
                "is_submitted": False,
                "is_locked": False,
                "can_submit": False,
                "reason": "Date is outside the active batch timeline.",
            }
        if not is_working:
            return {
                "session_type": session_type,
                "is_submitted": False,
                "is_locked": False,
                "can_submit": False,
                "reason": "Selected date is a non-working day.",
            }
        if target_date > today_local:
            return {
                "session_type": session_type,
                "is_submitted": False,
                "is_locked": False,
                "can_submit": False,
                "reason": "Cannot mark attendance for a future date.",
            }
        if target_date == today_local and local_time < open_time:
            return {
                "session_type": session_type,
                "is_submitted": False,
                "is_locked": False,
                "can_submit": False,
                "open_time": open_time.strftime("%H:%M"),
                "close_time": close_time.strftime("%H:%M"),
                "reason": f"{session_type.title()} attendance opens at {open_time.strftime('%H:%M')} ({tz}).",
            }
        if target_date == today_local and local_time >= close_time:
            return {
                "session_type": session_type,
                "is_submitted": False,
                "is_locked": False,
                "can_submit": False,
                "open_time": open_time.strftime("%H:%M"),
                "close_time": close_time.strftime("%H:%M"),
                "reason": f"{session_type.title()} attendance closed at {close_time.strftime('%H:%M')} ({tz}).",
            }
        return {
            "session_type": session_type,
            "is_submitted": False,
            "is_locked": False,
            "can_submit": True,
            "open_time": open_time.strftime("%H:%M"),
            "close_time": close_time.strftime("%H:%M"),
            "reason": "",
        }

    return {
        "batch_id": str(batch.id),
        "date": target_date.isoformat(),
        "timezone": str(tz),
        "today_local": today_local.isoformat(),
        "is_working_day": is_working,
        "within_timeline": within_timeline,
        "schedule": {
            "morning_open_time": schedule.morning_open_time.strftime("%H:%M"),
            "morning_close_time": schedule.morning_close_time.strftime("%H:%M"),
            "afternoon_open_time": schedule.afternoon_open_time.strftime("%H:%M"),
            "afternoon_close_time": schedule.afternoon_close_time.strftime("%H:%M"),
        },
        "morning": _session_state(
            AttendanceSession.SessionType.MORNING,
            schedule.morning_open_time,
            schedule.morning_close_time,
        ),
        "afternoon": _session_state(
            AttendanceSession.SessionType.AFTERNOON,
            schedule.afternoon_open_time,
            schedule.afternoon_close_time,
        ),
    }


@transaction.atomic
def submit_attendance_session(
    *,
    batch: Batch,
    target_date: date,
    session_type: str,
    records_payload: list[dict],
    tutor_user,
    confirmed: bool,
    now_utc=None,
) -> AttendanceSession:
    """Validate opening time, explicit confirmation, completeness, and lock attendance atomically."""
    now_utc = now_utc or timezone.now()
    if not confirmed:
        raise ValidationError({"confirmed": "Final review confirmation is required before submitting attendance."})

    if session_type not in (AttendanceSession.SessionType.MORNING, AttendanceSession.SessionType.AFTERNOON):
        raise ValidationError({"session_type": "Session type must be MORNING or AFTERNOON."})

    batch = assert_batch_allows_academic_activity(
        batch, target_date=target_date, now_utc=now_utc, action_label="attendance marking"
    )
    availability = get_session_availability(batch, target_date, now_utc=now_utc)
    sess_key = "morning" if session_type == AttendanceSession.SessionType.MORNING else "afternoon"
    sess_state = availability[sess_key]
    if sess_state["is_submitted"]:
        raise ValidationError({"session_type": sess_state["reason"]})
    if not sess_state["can_submit"]:
        raise ValidationError({"session_type": sess_state["reason"]})

    active_students = list(
        StudentProfile.objects.filter(batch=batch, user__is_active=True).order_by("registration_number")
    )
    if not active_students:
        raise ValidationError({"batch": "No active students enrolled in this batch."})

    active_map = {str(s.id): s for s in active_students}
    marked_map: dict[str, bool] = {}
    laptop_map: dict[str, bool | None] = {}
    for entry in records_payload or []:
        sid = str(entry.get("student_id") or "").strip()
        if sid not in active_map:
            raise ValidationError({"records": f"Student '{sid}' does not belong to this batch."})
        if "is_present" not in entry or not isinstance(entry["is_present"], bool):
            raise ValidationError({"records": "Every student must be explicitly marked Present or Absent."})
        is_pres = entry["is_present"]
        marked_map[sid] = is_pres
        raw_laptop = entry.get("brought_laptop")
        if not is_pres:
            laptop_map[sid] = None
        elif isinstance(raw_laptop, bool):
            laptop_map[sid] = raw_laptop
        else:
            laptop_map[sid] = None

    missing_ids = [sid for sid in active_map if sid not in marked_map]
    if missing_ids:
        raise ValidationError(
            {
                "records": (
                    f"{len(missing_ids)} student(s) are unmarked. Every student must be explicitly marked Present or Absent."
                )
            }
        )

    present_count = sum(1 for v in marked_map.values() if v)
    absent_count = len(active_students) - present_count
    without_laptop_count = sum(
        1 for sid, is_pres in marked_map.items() if is_pres and laptop_map.get(sid) is False
    )

    try:
        session_obj = AttendanceSession.objects.create(
            batch=batch,
            date=target_date,
            session_type=session_type,
            submitted_by=tutor_user,
            is_locked=True,
            total_students=len(active_students),
            present_count=present_count,
            absent_count=absent_count,
            without_laptop_count=without_laptop_count,
        )
    except IntegrityError:
        raise ValidationError({"session_type": f"{session_type.title()} attendance is already submitted and locked."})

    StudentAttendance.objects.bulk_create(
        [
            StudentAttendance(
                session=session_obj,
                student=active_map[sid],
                is_present=is_present,
                brought_laptop=laptop_map.get(sid),
            )
            for sid, is_present in marked_map.items()
        ],
        batch_size=500,
    )

    log_audit(
        actor=tutor_user,
        action="ATTENDANCE_SESSION_SUBMITTED",
        target_type="AttendanceSession",
        target_id=session_obj.id,
        college_id=batch.college_id,
        batch_id=batch.id,
        after_data={
            "date": target_date.isoformat(),
            "session_type": session_type,
            "total_students": len(active_students),
            "present_count": present_count,
            "absent_count": absent_count,
            "without_laptop_count": without_laptop_count,
        },
    )
    return session_obj


def get_student_attendance_summary(student: StudentProfile, *, start_date: date | None = None, end_date: date | None = None, now_utc=None) -> dict:
    """Calculate student attendance strictly from recorded sessions (unrecorded != absent)."""
    now_utc = now_utc or timezone.now()
    batch = ensure_batch_current_lifecycle(student.batch, now_utc=now_utc)
    today_local = get_batch_today(batch, now_utc)

    records_qs = StudentAttendance.objects.filter(student=student, session__batch=batch).select_related("session")
    all_records = list(records_qs)

    morning_records = [r for r in all_records if r.session.session_type == AttendanceSession.SessionType.MORNING]
    afternoon_records = [r for r in all_records if r.session.session_type == AttendanceSession.SessionType.AFTERNOON]

    present_morning = sum(1 for r in morning_records if r.is_present)
    present_afternoon = sum(1 for r in afternoon_records if r.is_present)
    total_recorded = len(all_records)
    total_attended = present_morning + present_afternoon

    percentage = round((total_attended / total_recorded) * 100, 1) if total_recorded > 0 else None

    # Calendar range (default last 35 days or batch timeline up to today/end_date)
    eff_start = start_date or (batch.actual_start_date or batch.planned_start_date or (today_local - timedelta(days=30)))
    eff_end = end_date or min(today_local, batch.end_date) if batch.end_date else (end_date or today_local)
    if eff_end < eff_start:
        eff_end = eff_start

    is_working_fn = build_working_day_checker(batch)
    batch_sessions_by_date: dict[date, set[str]] = {}
    for d, stype in AttendanceSession.objects.filter(
        batch=batch, date__gte=eff_start, date__lte=eff_end
    ).values_list("date", "session_type"):
        batch_sessions_by_date.setdefault(d, set()).add(stype)

    rec_by_date: dict[date, dict[str, tuple[bool, bool | None]]] = {}
    for r in all_records:
        if eff_start <= r.session.date <= eff_end:
            rec_by_date.setdefault(r.session.date, {})[r.session.session_type] = (r.is_present, r.brought_laptop)

    def _laptop_label(pair: tuple[bool, bool | None] | None) -> str:
        if pair is None:
            return "NOT_RECORDED"
        pres, lap = pair
        if not pres:
            return "NOT_APPLICABLE"
        if lap is True:
            return "BROUGHT"
        if lap is False:
            return "NOT_BROUGHT"
        return "NOT_RECORDED"

    unrecorded_sessions = 0
    without_laptop_sessions = sum(1 for r in all_records if r.is_present and r.brought_laptop is False)
    calendar_days = []
    cur = eff_start
    while cur <= eff_end:
        working = is_working_fn(cur)
        day_recs = rec_by_date.get(cur, {})
        m_pair = day_recs.get(AttendanceSession.SessionType.MORNING)
        a_pair = day_recs.get(AttendanceSession.SessionType.AFTERNOON)
        m_val = m_pair[0] if m_pair is not None else None
        a_val = a_pair[0] if a_pair is not None else None
        submitted_types = batch_sessions_by_date.get(cur, set())

        if not working:
            day_status = "NON_WORKING"
            ratio = None
        else:
            if AttendanceSession.SessionType.MORNING not in submitted_types:
                unrecorded_sessions += 1
            if AttendanceSession.SessionType.AFTERNOON not in submitted_types:
                unrecorded_sessions += 1

            recorded_vals = [v for v in (m_val, a_val) if v is not None]
            if not recorded_vals:
                day_status = "NOT_RECORDED"
                ratio = None
            else:
                att_cnt = sum(1 for v in recorded_vals if v)
                if att_cnt == 2:
                    day_status = "PRESENT"
                elif att_cnt == 1:
                    day_status = "PARTIAL"
                else:
                    day_status = "ABSENT"
                ratio = f"{att_cnt}/2"

        calendar_days.append(
            {
                "date": cur.isoformat(),
                "is_working_day": working,
                "status": day_status,
                "morning": "PRESENT" if m_val is True else ("ABSENT" if m_val is False else "NOT_RECORDED"),
                "afternoon": "PRESENT" if a_val is True else ("ABSENT" if a_val is False else "NOT_RECORDED"),
                "morning_laptop": _laptop_label(m_pair),
                "afternoon_laptop": _laptop_label(a_pair),
                "attendance_ratio": ratio,
            }
        )
        cur += timedelta(days=1)

    return {
        "attendance_percentage": percentage,
        "attended_sessions": total_attended,
        "total_recorded_sessions": total_recorded,
        "present_morning_sessions": present_morning,
        "total_morning_recorded": len(morning_records),
        "present_afternoon_sessions": present_afternoon,
        "total_afternoon_recorded": len(afternoon_records),
        "unrecorded_sessions": unrecorded_sessions,
        "without_laptop_sessions": without_laptop_sessions,
        "formula_note": "Percentage = (Attended recorded sessions / Total recorded sessions) × 100. Unrecorded sessions are never counted as absences.",
        "calendar_days": calendar_days,
    }


def build_attendance_export_workbook(*, batches: list[Batch], start_date: date, end_date: date) -> bytes:
    """Generate real .xlsx attendance export with columns: Reg No, Name, College, Department, Batch, Morning, Afternoon, Attendance/2, Laptop Status."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Attendance Report"

    headers = ["Reg No", "Name", "College", "Department", "Batch", "Morning", "Afternoon", "Attendance/2", "Laptop Status"]
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = openpyxl.styles.Font(bold=True)

    sessions = list(
        AttendanceSession.objects.filter(batch__in=batches, date__gte=start_date, date__lte=end_date)
        .select_related("batch")
        .order_by("date")
    )
    session_ids = [s.id for s in sessions]
    records_map: dict[tuple[str, date, str], tuple[bool, bool | None]] = {}
    for rec in StudentAttendance.objects.filter(session_id__in=session_ids).select_related("session"):
        records_map[(str(rec.student_id), rec.session.date, rec.session.session_type)] = (
            rec.is_present,
            rec.brought_laptop,
        )

    students = list(
        StudentProfile.objects.filter(batch__in=batches, user__is_active=True)
        .select_related("user", "batch__college", "department")
        .order_by("batch__name", "registration_number")
    )

    export_dates = []
    cur = start_date
    while cur <= end_date:
        export_dates.append(cur)
        cur += timedelta(days=1)

    without_laptop_sessions_total = 0

    for student in students:
        for d in export_dates:
            m_rec = records_map.get((str(student.id), d, AttendanceSession.SessionType.MORNING))
            a_rec = records_map.get((str(student.id), d, AttendanceSession.SessionType.AFTERNOON))
            m_val = m_rec[0] if m_rec else None
            a_val = a_rec[0] if a_rec else None
            m_lap = m_rec[1] if m_rec else None
            a_lap = a_rec[1] if a_rec else None

            if len(export_dates) > 1 and m_val is None and a_val is None:
                continue

            m_label = "Present" if m_val is True else ("Absent" if m_val is False else "Not Recorded")
            a_label = "Present" if a_val is True else ("Absent" if a_val is False else "Not Recorded")
            if m_val is None and a_val is None:
                ratio_label = "Not Recorded"
                laptop_label = "Not Recorded"
            else:
                att_cnt = (1 if m_val is True else 0) + (1 if a_val is True else 0)
                ratio_label = f"{att_cnt}/2"

                present_laptops = []
                if m_val is True:
                    present_laptops.append(m_lap)
                if a_val is True:
                    present_laptops.append(a_lap)

                if not present_laptops:
                    laptop_label = "Not Applicable"
                else:
                    without_cnt = sum(1 for v in present_laptops if v is False)
                    without_laptop_sessions_total += without_cnt
                    if without_cnt > 0:
                        laptop_label = "Did Not Bring Laptop"
                    elif all(v is True for v in present_laptops):
                        laptop_label = "Brought Laptop"
                    elif any(v is True for v in present_laptops):
                        laptop_label = "Brought Laptop"
                    else:
                        laptop_label = "Not Recorded"

            ws.append(
                [
                    student.registration_number,
                    student.user.full_name,
                    student.batch.college.name,
                    student.department.name if student.department else "-",
                    f"{student.batch.name} ({student.batch.code})",
                    m_label,
                    a_label,
                    ratio_label,
                    laptop_label,
                ]
            )

    ws.append(["Summary", "", "", "", "", "", "", "", f"Did Not Bring Laptop: {without_laptop_sessions_total} session(s)"])
    summary_row = ws.max_row
    for col_idx in range(1, len(headers) + 1):
        ws.cell(row=summary_row, column=col_idx).font = openpyxl.styles.Font(bold=True)

    widths = [18, 24, 26, 22, 26, 14, 14, 15, 24]
    for idx, width in enumerate(widths, start=1):
        col_letter = openpyxl.utils.get_column_letter(idx)
        ws.column_dimensions[col_letter].width = width

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
