from django.urls import path

from apps.students.views import StudentDashboardView

urlpatterns = [
    path("dashboard/", StudentDashboardView.as_view(), name="student-dashboard"),
]
