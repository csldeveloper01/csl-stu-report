from django.urls import path

from apps.attendance.views import CollegeAdminAttendanceExportView

urlpatterns = [
    path("export/", CollegeAdminAttendanceExportView.as_view(), name="college-admin-attendance-export"),
]
