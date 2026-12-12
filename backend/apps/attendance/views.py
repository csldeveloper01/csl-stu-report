from datetime import date, time, timedelta

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsCollegeAdminRole, IsStudentRole, IsSuperuserRole, IsTutorRole
from apps.attendance.models import AttendanceScheduleConfig, AttendanceSession, StudentAttendance
from apps.attendance.services import (
    build_attendance_export_workbook,
    get_session_availability,
    get_student_attendance_summary,
    submit_attendance_session,
)
from apps.organisations.models import Batch
from apps.students.models import StudentProfile
from apps.tutors.utils import get_tutor_active_batch_ids


def _parse_date_param(raw: str | None, default_date: date) -> date | None:
    if not raw:
        return default_date
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return None


class TutorAttendanceAvailabilityView(APIView):
    permission_classes = [IsTutorRole]

    def get(self, request, batch_id):
        batch_ids = set(str(b) for b in get_tutor_active_batch_ids(request.user))
        if str(batch_id) not in batch_ids:
            return Response(
                {"error": {"code": "forbidden_batch", "message": "You are not assigned to this batch.", "details": None}},
                status=status.HTTP_403_FORBIDDEN,
            )
        batch = get_object_or_404(Batch.objects.select_related("college"), id=batch_id)
        now_utc = timezone.now()
        from apps.organisations.lifecycle import get_batch_today

        today_local = get_batch_today(batch, now_utc)
        target_date = _parse_date_param(request.query_params.get("date"), today_local)
        if target_date is None:
            return Response(
                {"error": {"code": "invalid_date", "message": "Use YYYY-MM-DD date format.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        availability = get_session_availability(batch, target_date, now_utc=now_utc)
        students = list(
            StudentProfile.objects.filter(batch=batch, user__is_active=True)
            .select_related("user")
            .order_by("registration_number")
        )
        sessions = AttendanceSession.objects.filter(batch=batch, date=target_date).prefetch_related("records")
        rec_by_sess = {}
        laptop_by_sess = {}
        for sess in sessions:
            rec_by_sess[sess.session_type] = {str(r.student_id): r.is_present for r in sess.records.all()}
            laptop_by_sess[sess.session_type] = {str(r.student_id): r.brought_laptop for r in sess.records.all()}

        return Response(
            {
                **availability,
                "batch_name": batch.name,
                "batch_code": batch.code,
                "lifecycle_status": batch.lifecycle_status,
                "planned_start_date": batch.planned_start_date,
                "actual_start_date": batch.actual_start_date,
                "end_date": batch.end_date,
                "students": [
                    {
                        "student_id": str(s.id),
                        "full_name": s.user.full_name,
                        "registration_number": s.registration_number,
                        "morning_present": rec_by_sess.get(AttendanceSession.SessionType.MORNING, {}).get(str(s.id)),
                        "afternoon_present": rec_by_sess.get(AttendanceSession.SessionType.AFTERNOON, {}).get(str(s.id)),
                        "morning_laptop": laptop_by_sess.get(AttendanceSession.SessionType.MORNING, {}).get(str(s.id)),
                        "afternoon_laptop": laptop_by_sess.get(AttendanceSession.SessionType.AFTERNOON, {}).get(str(s.id)),
                    }
                    for s in students
                ],
            }
        )


class TutorAttendanceSubmitView(APIView):
    permission_classes = [IsTutorRole]

    def post(self, request, batch_id):
        batch_ids = set(str(b) for b in get_tutor_active_batch_ids(request.user))
        if str(batch_id) not in batch_ids:
            return Response(
                {"error": {"code": "forbidden_batch", "message": "You are not assigned to this batch.", "details": None}},
                status=status.HTTP_403_FORBIDDEN,
            )
        batch = get_object_or_404(Batch.objects.select_related("college"), id=batch_id)
        from apps.organisations.lifecycle import get_batch_today

        now_utc = timezone.now()
        today_local = get_batch_today(batch, now_utc)
        target_date = _parse_date_param(request.data.get("date"), today_local)
        if target_date is None:
            return Response(
                {"error": {"code": "invalid_date", "message": "Use YYYY-MM-DD date format.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        session_type = (request.data.get("session_type") or "").strip().upper()
        confirmed = bool(request.data.get("confirmed", False))
        records = request.data.get("records") or []

        session_obj = submit_attendance_session(
            batch=batch,
            target_date=target_date,
            session_type=session_type,
            records_payload=records,
            tutor_user=request.user,
            confirmed=confirmed,
            now_utc=now_utc,
        )
        return Response(
            {
                "id": str(session_obj.id),
                "batch_id": str(batch.id),
                "date": session_obj.date.isoformat(),
                "session_type": session_obj.session_type,
                "is_locked": session_obj.is_locked,
                "total_students": session_obj.total_students,
                "present_count": session_obj.present_count,
                "absent_count": session_obj.absent_count,
                "without_laptop_count": session_obj.without_laptop_count,
                "submitted_by_name": request.user.full_name,
                "submitted_at": session_obj.submitted_at,
            },
            status=status.HTTP_201_CREATED,
        )


class TutorAttendanceSessionListView(APIView):
    permission_classes = [IsTutorRole]

    def get(self, request, batch_id):
        batch_ids = set(str(b) for b in get_tutor_active_batch_ids(request.user))
        if str(batch_id) not in batch_ids:
            return Response(
                {"error": {"code": "forbidden_batch", "message": "You are not assigned to this batch.", "details": None}},
                status=status.HTTP_403_FORBIDDEN,
            )
        sessions = AttendanceSession.objects.filter(batch_id=batch_id).select_related("submitted_by").order_by("-date", "session_type")[:60]
        return Response(
            [
                {
                    "id": str(s.id),
                    "date": s.date.isoformat(),
                    "session_type": s.session_type,
                    "submitted_by_name": s.submitted_by.full_name,
                    "submitted_at": s.submitted_at,
                    "is_locked": s.is_locked,
                    "total_students": s.total_students,
                    "present_count": s.present_count,
                    "absent_count": s.absent_count,
                    "without_laptop_count": s.without_laptop_count,
                }
                for s in sessions
            ]
        )


class BaseAttendanceExportView(APIView):
    def _resolve_batches(self, request):
        raise NotImplementedError

    def get(self, request):
        batches = self._resolve_batches(request)
        batch_id = request.query_params.get("batch")
        if batch_id:
            batches = [b for b in batches if str(b.id) == str(batch_id)]
            if not batches:
                return Response(
                    {"error": {"code": "forbidden_batch", "message": "Batch not found or not accessible.", "details": None}},
                    status=status.HTTP_403_FORBIDDEN,
                )

        today = timezone.now().date()
        month_raw = request.query_params.get("month")
        if month_raw:
            try:
                year, month = [int(x) for x in month_raw.split("-")]
                import calendar

                start_date = date(year, month, 1)
                end_date = date(year, month, calendar.monthrange(year, month)[1])
            except Exception:
                return Response({"error": {"code": "invalid_month", "message": "Use YYYY-MM month format.", "details": None}}, status=400)
        else:
            date_raw = request.query_params.get("date")
            start_raw = request.query_params.get("start_date")
            end_raw = request.query_params.get("end_date")
            if date_raw:
                start_date = _parse_date_param(date_raw, today)
                end_date = start_date
            else:
                start_date = _parse_date_param(start_raw, today)
                end_date = _parse_date_param(end_raw, start_date or today)
            if not start_date or not end_date or end_date < start_date:
                return Response({"error": {"code": "invalid_range", "message": "Invalid date range.", "details": None}}, status=400)

        xlsx_bytes = build_attendance_export_workbook(batches=batches, start_date=start_date, end_date=end_date)
        resp = HttpResponse(
            xlsx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp["Content-Disposition"] = f'attachment; filename="csl_attendance_{start_date.isoformat()}_{end_date.isoformat()}.xlsx"'
        return resp


class TutorAttendanceExportView(BaseAttendanceExportView):
    permission_classes = [IsTutorRole]

    def _resolve_batches(self, request):
        batch_ids = get_tutor_active_batch_ids(request.user)
        return list(Batch.objects.filter(id__in=batch_ids).select_related("college"))


class CollegeAdminAttendanceExportView(BaseAttendanceExportView):
    permission_classes = [IsCollegeAdminRole]

    def _resolve_batches(self, request):
        college = request.user.college_admin_profile.college
        return list(Batch.objects.filter(college=college).select_related("college"))


class SuperuserAttendanceExportView(BaseAttendanceExportView):
    permission_classes = [IsSuperuserRole]

    def _resolve_batches(self, request):
        return list(Batch.objects.all().select_related("college"))


class StudentAttendanceView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request):
        student = StudentProfile.objects.select_related("batch__college").get(user=request.user)
        return Response(get_student_attendance_summary(student))


class AttendanceScheduleConfigView(APIView):
    """Read global attendance schedule (any authenticated user) or update it (Superuser only)."""

    def get_permissions(self):
        if self.request.method in ("PUT", "PATCH"):
            return [IsSuperuserRole()]
        return [IsAuthenticated()]

    @staticmethod
    def _serialize(cfg: AttendanceScheduleConfig) -> dict:
        return {
            "morning_open_time": cfg.morning_open_time.strftime("%H:%M"),
            "morning_close_time": cfg.morning_close_time.strftime("%H:%M"),
            "afternoon_open_time": cfg.afternoon_open_time.strftime("%H:%M"),
            "afternoon_close_time": cfg.afternoon_close_time.strftime("%H:%M"),
            "updated_at": cfg.updated_at,
        }

    @staticmethod
    def _parse_time(raw: str | None, field: str) -> time:
        if not raw or not isinstance(raw, str):
            raise ValueError(f"{field} is required in HH:MM format.")
        parts = raw.strip().split(":")
        if len(parts) not in (2, 3):
            raise ValueError(f"{field} must be in HH:MM format.")
        return time(int(parts[0]), int(parts[1]))

    def get(self, request):
        cfg = AttendanceScheduleConfig.get_solo()
        return Response(self._serialize(cfg))

    def put(self, request):
        return self._update(request)

    def patch(self, request):
        return self._update(request)

    def _update(self, request):
        cfg = AttendanceScheduleConfig.get_solo()
        try:
            m_open = self._parse_time(
                request.data.get("morning_open_time", cfg.morning_open_time.strftime("%H:%M")),
                "morning_open_time",
            )
            m_close = self._parse_time(
                request.data.get("morning_close_time", cfg.morning_close_time.strftime("%H:%M")),
                "morning_close_time",
            )
            a_open = self._parse_time(
                request.data.get("afternoon_open_time", cfg.afternoon_open_time.strftime("%H:%M")),
                "afternoon_open_time",
            )
            a_close = self._parse_time(
                request.data.get("afternoon_close_time", cfg.afternoon_close_time.strftime("%H:%M")),
                "afternoon_close_time",
            )
        except (ValueError, TypeError) as exc:
            return Response(
                {"error": {"code": "invalid_time", "message": str(exc), "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if m_open >= m_close:
            return Response(
                {"error": {"code": "invalid_range", "message": "Morning opening time must be earlier than morning closing time.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if a_open >= a_close:
            return Response(
                {"error": {"code": "invalid_range", "message": "Afternoon opening time must be earlier than afternoon closing time.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        cfg.morning_open_time = m_open
        cfg.morning_close_time = m_close
        cfg.afternoon_open_time = a_open
        cfg.afternoon_close_time = a_close
        cfg.updated_by = request.user
        cfg.save()
        return Response(self._serialize(cfg))
