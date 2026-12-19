from django.urls import path

from apps.attendance.views import (
    TutorAttendanceAvailabilityView,
    TutorAttendanceExportView,
    TutorAttendancePhotoUploadView,
    TutorAttendanceSessionListView,
    TutorAttendanceSubmissionView,
    TutorAttendanceSubmitView,
)

urlpatterns = [
    path("export/", TutorAttendanceExportView.as_view(), name="tutor-attendance-export"),
    path("photo-upload/", TutorAttendancePhotoUploadView.as_view(), name="tutor-attendance-photo-upload"),
    path("submissions/", TutorAttendanceSubmissionView.as_view(), name="tutor-attendance-submissions"),
    path("batches/<uuid:batch_id>/availability/", TutorAttendanceAvailabilityView.as_view(), name="tutor-attendance-availability"),
    path("batches/<uuid:batch_id>/submit/", TutorAttendanceSubmitView.as_view(), name="tutor-attendance-submit"),
    path("batches/<uuid:batch_id>/sessions/", TutorAttendanceSessionListView.as_view(), name="tutor-attendance-sessions"),
]
