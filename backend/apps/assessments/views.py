import os
import tempfile
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsCollegeAdminRole, IsStudentRole, IsSuperuserRole, IsTutorRole
from apps.assessments.models import Assessment, AssessmentResult, AssessmentResultHistory
from apps.assessments.services import (
    guess_assessment_column_mapping,
    upsert_assessment_result,
    validate_assessment_import_rows,
)
from apps.audit.services import log_audit
from apps.imports.services import parse_uploaded_tabular_file
from apps.organisations.models import Batch
from apps.students.models import StudentProfile
from apps.tutors.utils import get_tutor_active_batch_ids


def _serialize_assessment(a: Assessment) -> dict:
    return {
        "id": str(a.id),
        "batch": str(a.batch_id),
        "batch_name": a.batch.name,
        "batch_code": a.batch.code,
        "college_name": a.batch.department.college.name,
        "title": a.title,
        "assessment_date": a.assessment_date.isoformat(),
        "maximum_marks": float(a.maximum_marks),
        "results_count": getattr(a, "results_count", a.results.count()),
        "created_by_name": a.created_by.full_name,
        "created_at": a.created_at,
        "updated_at": a.updated_at,
    }


def _serialize_result(r: AssessmentResult) -> dict:
    max_m = float(r.assessment.maximum_marks)
    marks = float(r.marks_obtained)
    return {
        "id": str(r.id),
        "assessment_id": str(r.assessment_id),
        "assessment_title": r.assessment.title,
        "assessment_date": r.assessment.assessment_date.isoformat(),
        "maximum_marks": max_m,
        "student_id": str(r.student_id),
        "student_name": r.student.user.full_name,
        "registration_number": r.student.registration_number,
        "marks_obtained": marks,
        "percentage": round((marks / max_m) * 100, 1) if max_m > 0 else 0.0,
        "recorded_by_name": r.recorded_by.full_name,
        "updated_at": r.updated_at,
    }


class TutorAssessmentListCreateView(APIView):
    permission_classes = [IsTutorRole]

    def get(self, request):
        batch_ids = get_tutor_active_batch_ids(request.user)
        qs = (
            Assessment.objects.filter(batch_id__in=batch_ids)
            .select_related("batch__department__college", "created_by")
            .annotate(results_count=Count("results", distinct=True))
            .order_by("-assessment_date", "-created_at")
        )
        batch_filter = request.query_params.get("batch")
        if batch_filter:
            qs = qs.filter(batch_id=batch_filter)
        return Response([_serialize_assessment(a) for a in qs])

    @transaction.atomic
    def post(self, request):
        batch_ids = set(str(b) for b in get_tutor_active_batch_ids(request.user))
        batch_id = request.data.get("batch")
        if str(batch_id) not in batch_ids:
            return Response(
                {"error": {"code": "forbidden_batch", "message": "You are not assigned to this batch.", "details": None}},
                status=status.HTTP_403_FORBIDDEN,
            )
        batch = get_object_or_404(Batch.objects.select_related("department__college"), id=batch_id)
        title = (request.data.get("title") or "").strip()
        if not title:
            return Response({"error": {"code": "invalid_title", "message": "Assessment title is required.", "details": None}}, status=400)
        try:
            assess_date = date.fromisoformat(str(request.data.get("assessment_date")))
        except (TypeError, ValueError):
            return Response({"error": {"code": "invalid_date", "message": "Valid assessment_date (YYYY-MM-DD) is required.", "details": None}}, status=400)
        try:
            max_marks = Decimal(str(request.data.get("maximum_marks")))
        except (InvalidOperation, TypeError, ValueError):
            return Response({"error": {"code": "invalid_max_marks", "message": "Valid positive maximum_marks is required.", "details": None}}, status=400)
        if max_marks <= Decimal("0"):
            return Response({"error": {"code": "invalid_max_marks", "message": "Maximum marks must be greater than zero.", "details": None}}, status=400)

        assess = Assessment.objects.create(
            batch=batch,
            title=title,
            assessment_date=assess_date,
            maximum_marks=max_marks,
            created_by=request.user,
        )
        log_audit(
            actor=request.user,
            action="ASSESSMENT_CREATED",
            target_type="Assessment",
            target_id=assess.id,
            college_id=batch.department.college_id,
            batch_id=batch.id,
            after_data={"title": title, "assessment_date": assess_date.isoformat(), "maximum_marks": str(max_marks)},
            request=request,
        )
        return Response(_serialize_assessment(assess), status=status.HTTP_201_CREATED)


class TutorAssessmentDetailView(APIView):
    permission_classes = [IsTutorRole]

    def get(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        assess = get_object_or_404(
            Assessment.objects.select_related("batch__department__college", "created_by"),
            id=pk,
            batch_id__in=batch_ids,
        )
        results = list(
            AssessmentResult.objects.filter(assessment=assess)
            .select_related("student__user", "assessment", "recorded_by")
            .order_by("student__registration_number")
        )
        history = list(
            AssessmentResultHistory.objects.filter(assessment=assess)
            .select_related("student__user", "modified_by")
            .order_by("-created_at")[:100]
        )
        students = list(
            StudentProfile.objects.filter(batch=assess.batch, user__is_active=True)
            .select_related("user")
            .order_by("registration_number")
        )
        return Response(
            {
                "assessment": _serialize_assessment(assess),
                "results": [_serialize_result(r) for r in results],
                "batch_students": [
                    {"id": str(s.id), "full_name": s.user.full_name, "registration_number": s.registration_number}
                    for s in students
                ],
                "history": [
                    {
                        "id": str(h.id),
                        "student_name": h.student.user.full_name,
                        "registration_number": h.student.registration_number,
                        "previous_marks": float(h.previous_marks) if h.previous_marks is not None else None,
                        "new_marks": float(h.new_marks),
                        "modified_by_name": h.modified_by.full_name,
                        "reason": h.reason,
                        "created_at": h.created_at,
                    }
                    for h in history
                ],
            }
        )


class TutorAssessmentImportParseView(APIView):
    permission_classes = [IsTutorRole]

    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        assess = get_object_or_404(Assessment.objects.select_related("batch"), id=pk, batch_id__in=batch_ids)
        uploaded = request.FILES.get("file")
        if not uploaded:
            return Response({"error": {"code": "missing_file", "message": "Upload a CSV or XLSX marks file.", "details": None}}, status=400)
        ext = os.path.splitext(uploaded.name or "")[1].lower()
        file_type = "XLSX" if ext in (".xlsx", ".xlsm") else "CSV"
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=ext or ".csv") as tmp:
                for chunk in uploaded.chunks():
                    tmp.write(chunk)
                tmp_path = tmp.name
            parsed = parse_uploaded_tabular_file(tmp_path, file_type)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)

        mapping = guess_assessment_column_mapping(parsed["headers"])
        if request.data.get("registration_number_column"):
            mapping["registration_number"] = str(request.data["registration_number_column"])
        if request.data.get("marks_column"):
            mapping["marks_obtained"] = str(request.data["marks_column"])
        if not mapping["registration_number"] or not mapping["marks_obtained"]:
            return Response(
                {
                    "error": {
                        "code": "mapping_required",
                        "message": "File must contain Registration Number and Marks Obtained columns.",
                        "details": {"headers": parsed["headers"], "suggested_mapping": mapping},
                    }
                },
                status=400,
            )

        validation = validate_assessment_import_rows(assess, parsed["rows"], mapping)
        return Response(validation)


class TutorAssessmentImportConfirmView(APIView):
    permission_classes = [IsTutorRole]

    @transaction.atomic
    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        assess = get_object_or_404(Assessment.objects.select_related("batch__department"), id=pk, batch_id__in=batch_ids)
        rows = request.data.get("rows") or []
        valid_rows = [r for r in rows if r.get("status") == "VALID" and r.get("student_id")]
        if not valid_rows:
            return Response({"error": {"code": "no_valid_rows", "message": "No valid student mark rows to import.", "details": None}}, status=400)

        student_map = {
            str(s.id): s
            for s in StudentProfile.objects.filter(batch=assess.batch, id__in=[r["student_id"] for r in valid_rows])
        }
        saved_count = 0
        for r in valid_rows:
            student = student_map.get(str(r["student_id"]))
            if not student:
                continue
            marks_val = Decimal(str(r["marks_obtained"]))
            upsert_assessment_result(
                assessment=assess,
                student=student,
                marks_obtained=marks_val,
                actor=request.user,
                reason="Imported via marks sheet",
            )
            saved_count += 1

        return Response({"saved_count": saved_count, "assessment": _serialize_assessment(assess)})


class TutorAssessmentResultUpsertView(APIView):
    permission_classes = [IsTutorRole]

    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        assess = get_object_or_404(Assessment.objects.select_related("batch__department"), id=pk, batch_id__in=batch_ids)
        student_id = request.data.get("student_id")
        student = get_object_or_404(StudentProfile.objects.select_related("user"), id=student_id, batch=assess.batch)
        try:
            marks_val = Decimal(str(request.data.get("marks_obtained")))
        except (InvalidOperation, TypeError, ValueError):
            return Response({"error": {"code": "invalid_marks", "message": "Valid numeric marks_obtained is required.", "details": None}}, status=400)
        reason = str(request.data.get("reason") or "")
        res = upsert_assessment_result(
            assessment=assess,
            student=student,
            marks_obtained=marks_val,
            actor=request.user,
            reason=reason,
        )
        return Response(_serialize_result(res))


class TutorAssessmentSampleCsvView(APIView):
    permission_classes = [IsTutorRole]

    def get(self, request):
        csv_text = "registration_number,marks_obtained\n26CS1048,88\n23CSEABX,92.5\n"
        resp = HttpResponse(csv_text, content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="csl_assessment_marks_template.csv"'
        return resp


class CollegeAdminAssessmentListView(APIView):
    permission_classes = [IsCollegeAdminRole]

    def get(self, request):
        college = request.user.college_admin_profile.college
        qs = (
            Assessment.objects.filter(batch__department__college=college)
            .select_related("batch__department__college", "created_by")
            .annotate(results_count=Count("results", distinct=True))
            .order_by("-assessment_date", "-created_at")
        )
        return Response([_serialize_assessment(a) for a in qs])


class CollegeAdminAssessmentDetailView(APIView):
    permission_classes = [IsCollegeAdminRole]

    def get(self, request, pk):
        college = request.user.college_admin_profile.college
        assess = get_object_or_404(
            Assessment.objects.select_related("batch__department__college", "created_by"),
            id=pk,
            batch__department__college=college,
        )
        results = AssessmentResult.objects.filter(assessment=assess).select_related("student__user", "assessment", "recorded_by")
        return Response(
            {
                "assessment": _serialize_assessment(assess),
                "results": [_serialize_result(r) for r in results],
            }
        )


class SuperuserAssessmentListView(APIView):
    permission_classes = [IsSuperuserRole]

    def get(self, request):
        qs = (
            Assessment.objects.select_related("batch__department__college", "created_by")
            .annotate(results_count=Count("results", distinct=True))
            .order_by("-assessment_date", "-created_at")[:100]
        )
        return Response([_serialize_assessment(a) for a in qs])


class StudentAssessmentListView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request):
        student = StudentProfile.objects.get(user=request.user)
        results = (
            AssessmentResult.objects.filter(student=student)
            .select_related("assessment", "student__user", "recorded_by")
            .order_by("-assessment__assessment_date", "-updated_at")
        )
        return Response([_serialize_result(r) for r in results])
