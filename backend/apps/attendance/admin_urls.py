from django.urls import path

from apps.attendance.views import (
    SuperuserAttendanceExportView,
    SuperuserTutorAttendanceListView,
    SuperuserTutorAttendancePhotoUrlView,
    SuperuserTutorAttendanceReviewView,
)

urlpatterns = [
    path("export/", SuperuserAttendanceExportView.as_view(), name="admin-attendance-export"),
    path("tutor-submissions/", SuperuserTutorAttendanceListView.as_view(), name="admin-tutor-attendance-list"),
    path("tutor-submissions/<uuid:pk>/photo/", SuperuserTutorAttendancePhotoUrlView.as_view(), name="admin-tutor-attendance-photo"),
    path("tutor-submissions/<uuid:pk>/review/", SuperuserTutorAttendanceReviewView.as_view(), name="admin-tutor-attendance-review"),
]
