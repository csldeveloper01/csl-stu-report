from datetime import date, time, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsCollegeAdminRole, IsStudentRole, IsSuperuserRole, IsTutorRole
from apps.attendance.models import (
    AttendancePhotoEvidence,
    AttendanceScheduleConfig,
    AttendanceSession,
    StudentAttendance,
    TutorAttendanceSubmission,
)
from apps.attendance.storage import (
    StorageConfigurationError,
    StorageOperationError,
    build_attendance_object_key,
    generate_presigned_view_url,
    upload_private_object,
    validate_and_inspect_image,
)
from apps.audit.services import log_audit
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


def _serialize_tutor_submission(sub: TutorAttendanceSubmission) -> dict:
    ev = sub.photo_evidence
    photo_expired = bool(ev.is_expired) if ev else True
    photo_available = bool(ev and not ev.is_expired)
    return {
        "id": str(sub.id),
        "tutor_id": str(sub.tutor_id),
        "tutor_name": sub.tutor.full_name,
        "tutor_email": sub.tutor.email,
        "batch_id": str(sub.batch_id) if sub.batch_id else None,
        "batch_name": sub.batch.name if sub.batch else "No Batch",
        "batch_code": sub.batch.code if sub.batch else "",
        "date": sub.date.isoformat(),
        "session_type": sub.session_type,
        "course_id": str(sub.course_id) if sub.course_id else None,
        "course_name": sub.course_title_snapshot or (sub.course.title if sub.course else None),
        "subtopics": sub.subtopic_snapshots or [],
        "assessment_work": sub.assessment_work,
        "project_work": sub.project_work,
        "activity_description": sub.activity_description,
        "activity_plan": sub.activity_plan,
        "status": (
            TutorAttendanceSubmission.Status.EXPIRED_EVIDENCE
            if sub.status == TutorAttendanceSubmission.Status.PENDING_VERIFICATION and photo_expired
            else sub.status
        ),
        "submitted_at": sub.submitted_at,
        "reviewed_by_name": sub.reviewed_by.full_name if sub.reviewed_by else None,
        "reviewed_at": sub.reviewed_at,
        "review_reason": sub.review_reason,
        "photo_evidence": (
            {
                "id": str(ev.id),
                "original_filename": ev.original_filename,
                "content_type": ev.content_type,
                "file_size": ev.file_size,
                "uploaded_at": ev.uploaded_at,
                "expires_at": ev.expires_at,
                "deletion_status": ev.deletion_status,
                "photo_available": photo_available,
                "photo_expired": photo_expired,
            }
            if ev
            else None
        ),
    }


class TutorAttendancePhotoUploadView(APIView):
    """Upload a private tutor attendance photograph to Neon Object Storage with 36h retention."""

    permission_classes = [IsTutorRole]

    def post(self, request):
        from apps.organisations.lifecycle import get_batch_today

        batch_id = request.data.get("batch_id")
        if batch_id:
            if str(batch_id) not in {str(b) for b in get_tutor_active_batch_ids(request.user)}:
                return Response(
                    {"error": {"code": "forbidden_batch", "message": "You are not assigned to this batch.", "details": None}},
                    status=status.HTTP_403_FORBIDDEN,
                )
            batch = get_object_or_404(Batch, id=batch_id)
            default_date = get_batch_today(batch)
        else:
            default_date = timezone.now().date()

        raw_date = request.data.get("date")
        if raw_date:
            try:
                target_date = date.fromisoformat(str(raw_date))
            except ValueError:
                return Response(
                    {"error": {"code": "invalid_date", "message": "Valid date (YYYY-MM-DD) is required.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            target_date = default_date

        data, content_type, ext, safe_name = validate_and_inspect_image(request.FILES.get("photo"))
        object_key = build_attendance_object_key(request.user.id, target_date, ext)

        try:
            bucket = upload_private_object(key=object_key, data=data, content_type=content_type)
        except (StorageConfigurationError, StorageOperationError) as exc:
            return Response(
                {"error": {"code": "storage_unavailable", "message": str(exc), "details": None}},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        now = timezone.now()
        retention_hours = getattr(settings, "ATTENDANCE_PHOTO_RETENTION_HOURS", 36)
        evidence = AttendancePhotoEvidence.objects.create(
            object_key=object_key,
            bucket_name=bucket,
            original_filename=safe_name,
            content_type=content_type,
            file_size=len(data),
            uploaded_by=request.user,
            uploaded_at=now,
            expires_at=now + timedelta(hours=retention_hours),
        )
        log_audit(
            actor=request.user,
            action="TUTOR_ATTENDANCE_PHOTO_UPLOADED",
            target_type="AttendancePhotoEvidence",
            target_id=evidence.id,
            batch_id=batch_id if batch_id else None,
            after_data={
                "original_filename": safe_name,
                "content_type": content_type,
                "file_size": len(data),
                "expires_at": evidence.expires_at.isoformat(),
            },
            request=request,
        )
        return Response(
            {
                "id": str(evidence.id),
                "original_filename": evidence.original_filename,
                "content_type": evidence.content_type,
                "file_size": evidence.file_size,
                "uploaded_at": evidence.uploaded_at,
                "expires_at": evidence.expires_at,
            },
            status=status.HTTP_201_CREATED,
        )


class TutorAttendanceSubmissionView(APIView):
    """List or submit daily tutor attendance + photo evidence + activity plan."""

    permission_classes = [IsTutorRole]

    def get(self, request):
        qs = (
            TutorAttendanceSubmission.objects.filter(tutor=request.user)
            .select_related("tutor", "batch", "reviewed_by", "photo_evidence")
            .order_by("-date", "-submitted_at")[:50]
        )
        return Response([_serialize_tutor_submission(s) for s in qs])

    @transaction.atomic
    def post(self, request):
        from apps.courses.models import BatchCourseAssignment, Course, CourseSubtopic, CourseTopic
        from apps.organisations.lifecycle import get_batch_today

        batch_id = request.data.get("batch_id") or None
        batch = None
        if batch_id is not None:
            if str(batch_id) not in {str(b) for b in get_tutor_active_batch_ids(request.user)}:
                return Response(
                    {"error": {"code": "forbidden_batch", "message": "You are not assigned to this batch.", "details": None}},
                    status=status.HTTP_403_FORBIDDEN,
                )
            batch = get_object_or_404(Batch.objects.select_related("college"), id=batch_id)
            batch_today = get_batch_today(batch)
        else:
            batch_today = timezone.localdate()

        raw_date = request.data.get("date")
        if raw_date:
            try:
                target_date = date.fromisoformat(str(raw_date))
            except (TypeError, ValueError):
                return Response(
                    {"error": {"code": "invalid_date", "message": "Valid date (YYYY-MM-DD) is required.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            target_date = batch_today

        if target_date != batch_today:
            return Response(
                {
                    "error": {
                        "code": "invalid_attendance_date",
                        "message": f"Tutor attendance can only be submitted for the current date ({batch_today.isoformat()}) in the batch timezone.",
                        "details": {"batch_today": batch_today.isoformat(), "submitted_date": target_date.isoformat()},
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        session_type = str(request.data.get("session_type") or AttendanceSession.SessionType.MORNING).upper()
        if session_type not in (AttendanceSession.SessionType.MORNING, AttendanceSession.SessionType.AFTERNOON):
            return Response(
                {"error": {"code": "invalid_session", "message": "session_type must be MORNING or AFTERNOON.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        course_id = request.data.get("course_id") or None
        raw_topic_ids = request.data.get("topic_ids") or []
        if not isinstance(raw_topic_ids, list):
            return Response(
                {"error": {"code": "invalid_topics", "message": "topic_ids must be a list.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_subtopic_ids = request.data.get("subtopic_ids") or []
        if not isinstance(raw_subtopic_ids, list):
            return Response(
                {"error": {"code": "invalid_subtopics", "message": "subtopic_ids must be a list.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if (raw_topic_ids or raw_subtopic_ids) and not course_id:
            return Response(
                {"error": {"code": "course_required", "message": "A course must be selected when topics are provided.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        course_obj = None
        subtopic_objs = []
        subtopic_snapshots = []
        if course_id:
            if batch is None:
                return Response(
                    {"error": {"code": "batch_required_for_course", "message": "Course and topic selection require a batch.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not BatchCourseAssignment.objects.filter(batch=batch, course_id=course_id, is_active=True).exists():
                return Response(
                    {"error": {"code": "invalid_course", "message": "Selected course is not assigned to this batch.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            course_obj = get_object_or_404(Course, id=course_id)
            unique_topic_ids = list(dict.fromkeys(str(tid) for tid in raw_topic_ids if tid))
            if unique_topic_ids:
                topic_objs = list(
                    CourseTopic.objects.filter(id__in=unique_topic_ids, course=course_obj).order_by("order_index")
                )
                if len(topic_objs) != len(unique_topic_ids):
                    return Response(
                        {"error": {"code": "invalid_topics", "message": "One or more selected topics do not belong to the selected course.", "details": None}},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                subtopic_snapshots.extend(
                    {"id": str(t.id), "title": t.title, "topic_title": t.title}
                    for t in topic_objs
                )
            unique_sub_ids = list(dict.fromkeys(str(sid) for sid in raw_subtopic_ids if sid))
            if unique_sub_ids:
                subtopic_objs = list(
                    CourseSubtopic.objects.filter(id__in=unique_sub_ids, topic__course=course_obj)
                    .select_related("topic")
                    .order_by("topic__order_index", "order_index")
                )
                if len(subtopic_objs) != len(unique_sub_ids):
                    return Response(
                        {"error": {"code": "invalid_subtopics", "message": "One or more selected subtopics do not belong to the selected course.", "details": None}},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                subtopic_snapshots.extend(
                    {"id": str(st.id), "title": st.title, "topic_title": st.topic.title}
                    for st in subtopic_objs
                )

        assessment_work = str(request.data.get("assessment_work") or "").strip()[:255]
        project_work = str(request.data.get("project_work") or "").strip()[:255]
        activity_description = str(request.data.get("activity_description") or "").strip()[:2000]
        activity_plan = str(request.data.get("activity_plan") or "").strip()

        if not activity_plan:
            parts = []
            if course_obj:
                parts.append(f"Course: {course_obj.title}")
            if subtopic_snapshots:
                parts.append(f"Subtopics: {', '.join(s['title'] for s in subtopic_snapshots)}")
            if assessment_work:
                parts.append(f"Assessment: {assessment_work}")
            if project_work:
                parts.append(f"Project: {project_work}")
            if activity_description:
                parts.append(f"Notes: {activity_description}")
            activity_plan = " | ".join(parts)

        if len(activity_plan) < 3:
            return Response(
                {"error": {"code": "activity_required", "message": "Select a course/subtopic, assessment, project, or enter an activity description.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        photo_id = request.data.get("photo_evidence_id")
        if not photo_id:
            return Response(
                {"error": {"code": "photo_required", "message": "Attendance photograph upload is required.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        evidence = get_object_or_404(
            AttendancePhotoEvidence.objects.select_for_update(),
            id=photo_id,
            uploaded_by=request.user,
        )
        if evidence.is_expired:
            return Response(
                {"error": {"code": "evidence_expired", "message": "Uploaded photograph has expired. Please upload a new photo.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if hasattr(evidence, "attendance_submission") and evidence.attendance_submission is not None:
            return Response(
                {"error": {"code": "photo_already_used", "message": "This photograph is already linked to an attendance submission.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )

        if batch is None and TutorAttendanceSubmission.objects.filter(
            tutor=request.user, batch__isnull=True, date=target_date
        ).exists():
            return Response(
                {
                    "error": {
                        "code": "duplicate_submission",
                        "message": "Tutor attendance for this date has already been submitted.",
                        "details": None,
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )

        try:
            sub = TutorAttendanceSubmission.objects.create(
                tutor=request.user,
                batch=batch,
                date=target_date,
                session_type=session_type,
                course=course_obj,
                course_title_snapshot=course_obj.title if course_obj else "",
                subtopic_snapshots=subtopic_snapshots,
                assessment_work=assessment_work,
                project_work=project_work,
                activity_description=activity_description,
                activity_plan=activity_plan[:2000],
                photo_evidence=evidence,
                status=TutorAttendanceSubmission.Status.PENDING_VERIFICATION,
            )
            if subtopic_objs:
                sub.subtopics.set(subtopic_objs)
        except IntegrityError:
            return Response(
                {
                    "error": {
                        "code": "duplicate_submission",
                        "message": "Tutor attendance for this batch, date, and session has already been submitted.",
                        "details": None,
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )

        log_audit(
            actor=request.user,
            action="TUTOR_ATTENDANCE_SUBMITTED",
            target_type="TutorAttendanceSubmission",
            target_id=sub.id,
            college_id=batch.college_id if batch else None,
            batch_id=batch.id if batch else None,
            after_data={
                "date": target_date.isoformat(),
                "session_type": session_type,
                "photo_evidence_id": str(evidence.id),
            },
            request=request,
        )
        return Response(_serialize_tutor_submission(sub), status=status.HTTP_201_CREATED)


class SuperuserTutorAttendanceListView(APIView):
    """Super Admin list of tutor attendance submissions awaiting or past manual verification."""

    permission_classes = [IsSuperuserRole]

    def get(self, request):
        qs = TutorAttendanceSubmission.objects.select_related(
            "tutor", "batch", "reviewed_by", "photo_evidence"
        ).order_by("-date", "-submitted_at")
        status_param = request.query_params.get("status")
        if status_param:
            qs = qs.filter(status=status_param)
        batch_param = request.query_params.get("batch")
        if batch_param:
            qs = qs.filter(batch_id=batch_param)
        return Response([_serialize_tutor_submission(s) for s in qs[:100]])


class SuperuserTutorAttendancePhotoUrlView(APIView):
    """Generate a short-lived presigned URL for an authorized Super Admin if evidence has not expired."""

    permission_classes = [IsSuperuserRole]

    def get(self, request, pk):
        sub = get_object_or_404(
            TutorAttendanceSubmission.objects.select_related("photo_evidence", "batch"),
            id=pk,
        )
        ev = sub.photo_evidence
        if ev is None or ev.is_expired:
            return Response(
                {
                    "error": {
                        "code": "evidence_expired",
                        "message": "Attendance photograph has expired after 36 hours and is no longer available.",
                        "details": None,
                    }
                },
                status=status.HTTP_410_GONE,
            )

        ttl = getattr(settings, "ATTENDANCE_PHOTO_PRESIGNED_TTL_SECONDS", 300)
        try:
            signed_url = generate_presigned_view_url(bucket=ev.bucket_name, key=ev.object_key, expires_in=ttl)
        except (StorageConfigurationError, StorageOperationError) as exc:
            return Response(
                {"error": {"code": "storage_unavailable", "message": str(exc), "details": None}},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        log_audit(
            actor=request.user,
            action="TUTOR_ATTENDANCE_PHOTO_VIEWED",
            target_type="AttendancePhotoEvidence",
            target_id=ev.id,
            college_id=sub.batch.college_id if sub.batch else None,
            batch_id=sub.batch_id,
            request=request,
        )
        return Response({"url": signed_url, "expires_in_seconds": ttl})


class SuperuserTutorAttendanceReviewView(APIView):
    """Manual Super Admin approval or rejection of tutor attendance."""

    permission_classes = [IsSuperuserRole]

    @transaction.atomic
    def post(self, request, pk):
        sub = get_object_or_404(
            TutorAttendanceSubmission.objects.select_for_update(of=("self",)).select_related(
                "tutor", "batch", "photo_evidence"
            ),
            id=pk,
        )
        if sub.tutor_id == request.user.id:
            return Response(
                {"error": {"code": "self_approval_forbidden", "message": "A tutor cannot approve their own attendance.", "details": None}},
                status=status.HTTP_403_FORBIDDEN,
            )

        decision = str(request.data.get("decision") or "").upper()
        if decision not in (TutorAttendanceSubmission.Status.APPROVED, TutorAttendanceSubmission.Status.REJECTED):
            return Response(
                {"error": {"code": "invalid_decision", "message": "Decision must be APPROVED or REJECTED.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reason = str(request.data.get("reason") or "").strip()[:1000]
        if decision == TutorAttendanceSubmission.Status.REJECTED and not reason:
            return Response(
                {"error": {"code": "reason_required", "message": "A reason is required when rejecting attendance.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        old_status = sub.status
        if old_status == TutorAttendanceSubmission.Status.APPROVED:
            return Response(
                {"error": {"code": "already_approved", "message": "Attendance submission is already approved.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )
        if old_status == TutorAttendanceSubmission.Status.REJECTED and decision == TutorAttendanceSubmission.Status.APPROVED:
            return Response(
                {"error": {"code": "already_rejected", "message": "Rejected attendance cannot be approved directly.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )
        sub.status = decision
        sub.reviewed_by = request.user
        sub.reviewed_at = timezone.now()
        sub.review_reason = reason
        sub.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_reason"])

        log_audit(
            actor=request.user,
            action="TUTOR_ATTENDANCE_REVIEWED",
            target_type="TutorAttendanceSubmission",
            target_id=sub.id,
            college_id=sub.batch.college_id if sub.batch else None,
            batch_id=sub.batch_id,
            before_data={"status": old_status},
            after_data={"status": decision, "reason": reason},
            request=request,
        )
        return Response(_serialize_tutor_submission(sub))
