from django.urls import path

from apps.attendance.views import StudentAttendanceView

urlpatterns = [
    path("", StudentAttendanceView.as_view(), name="student-attendance"),
]
