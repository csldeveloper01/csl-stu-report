from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response


from apps.accounts.views import AdminEmailDiagnosticsView, AdminInvitationOutboxProcessView
from apps.analytics.views import SuperuserOverviewView
from apps.attendance.views import AttendanceScheduleConfigView
from apps.organisations.views import AdminDangerZoneResetExecuteView, AdminDangerZoneResetPreviewView

@api_view(["GET"])
@permission_classes([AllowAny])
def health_check(request):
    return Response({"status": "ok", "service": "csl-platform-api"})


urlpatterns = [
    path("", health_check, name="root-health-check"),
    path("django-admin/", admin.site.urls),
    path("api/health/", health_check, name="health-check"),
    # OpenAPI / Swagger
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    # Core APIs
    path("api/auth/", include("apps.accounts.urls")),
    path("api/audit/", include("apps.audit.urls")),
    path("api/organisations/", include("apps.organisations.urls")),
    path("api/admin/overview/", SuperuserOverviewView.as_view(), name="admin-overview"),
    path("api/admin/danger-zone/reset-preview/", AdminDangerZoneResetPreviewView.as_view(), name="admin-danger-zone-reset-preview"),
    path("api/admin/danger-zone/reset-execute/", AdminDangerZoneResetExecuteView.as_view(), name="admin-danger-zone-reset-execute"),
    path("api/admin/invitations/outbox/", AdminInvitationOutboxProcessView.as_view(), name="admin-invitation-outbox"),
    path("api/admin/invitations/diagnostics/", AdminEmailDiagnosticsView.as_view(), name="admin-email-diagnostics"),
    path("api/admin/", include("apps.imports.admin_urls")),
    path("api/admin/students/", include("apps.students.admin_urls")),
    path("api/admin/tutors/", include("apps.tutors.admin_urls")),
    path("api/admin/college-admins/", include("apps.organisations.college_admin_urls")),
    path("api/admin/super-admins/", include("apps.accounts.admin_urls")),
    path("api/admin/attendance/", include("apps.attendance.admin_urls")),
    path("api/attendance/schedule/", AttendanceScheduleConfigView.as_view(), name="attendance-schedule-config"),
    path("api/admin/assessments/", include("apps.assessments.admin_urls")),
    path("api/tutor/", include("apps.tutors.urls")),
    path("api/tutor/coding/", include("apps.coding.tutor_urls")),
    path("api/tutor/courses/", include("apps.courses.tutor_urls")),
    path("api/tutor/projects/", include("apps.projects.tutor_urls")),
    path("api/tutor/attendance/", include("apps.attendance.tutor_urls")),
    path("api/tutor/assessments/", include("apps.assessments.tutor_urls")),
    path("api/student/", include("apps.students.urls")),
    path("api/student/coding/", include("apps.coding.student_urls")),
    path("api/student/courses/", include("apps.courses.student_urls")),
    path("api/student/projects/", include("apps.projects.student_urls")),
    path("api/student/attendance/", include("apps.attendance.student_urls")),
    path("api/student/assessments/", include("apps.assessments.student_urls")),
    path("api/college-admin/", include("apps.analytics.college_admin_urls")),
    path("api/college-admin/attendance/", include("apps.attendance.college_admin_urls")),
    path("api/college-admin/assessments/", include("apps.assessments.college_admin_urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
