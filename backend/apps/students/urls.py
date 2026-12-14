from django.urls import path

from apps.students.views import StudentDashboardView, StudentRegistrationNumberUpdateView

urlpatterns = [
    path("dashboard/", StudentDashboardView.as_view(), name="student-dashboard"),
    path(
        "update-registration-number/",
        StudentRegistrationNumberUpdateView.as_view(),
        name="student-update-registration-number",
    ),
]
