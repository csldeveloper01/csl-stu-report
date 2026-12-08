from django.urls import path

from apps.attendance.views import (
    TutorAttendanceAvailabilityView,
    TutorAttendanceExportView,
    TutorAttendanceSessionListView,
    TutorAttendanceSubmitView,
)

urlpatterns = [
    path("export/", TutorAttendanceExportView.as_view(), name="tutor-attendance-export"),
    path("batches/<uuid:batch_id>/availability/", TutorAttendanceAvailabilityView.as_view(), name="tutor-attendance-availability"),
    path("batches/<uuid:batch_id>/submit/", TutorAttendanceSubmitView.as_view(), name="tutor-attendance-submit"),
    path("batches/<uuid:batch_id>/sessions/", TutorAttendanceSessionListView.as_view(), name="tutor-attendance-sessions"),
]
