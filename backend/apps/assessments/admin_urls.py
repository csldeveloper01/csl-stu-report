from django.urls import path

from apps.assessments.views import SuperuserAssessmentListView

urlpatterns = [
    path("", SuperuserAssessmentListView.as_view(), name="admin-assessments"),
]
