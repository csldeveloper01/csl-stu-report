from django.urls import path

from apps.projects.views import StudentProjectListView, StudentProjectSubmitView

urlpatterns = [
    path("", StudentProjectListView.as_view(), name="student-projects"),
    path("<uuid:assignment_id>/submit/", StudentProjectSubmitView.as_view(), name="student-project-submit"),
]
