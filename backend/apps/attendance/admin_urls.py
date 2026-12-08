from django.urls import path

from apps.attendance.views import SuperuserAttendanceExportView

urlpatterns = [
    path("export/", SuperuserAttendanceExportView.as_view(), name="admin-attendance-export"),
]
