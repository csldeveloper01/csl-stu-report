from django.urls import path

from apps.assessments.views import StudentAssessmentListView

urlpatterns = [
    path("", StudentAssessmentListView.as_view(), name="student-assessments"),
]
