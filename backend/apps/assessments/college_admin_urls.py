from django.urls import path

from apps.assessments.views import CollegeAdminAssessmentDetailView, CollegeAdminAssessmentListView

urlpatterns = [
    path("", CollegeAdminAssessmentListView.as_view(), name="college-admin-assessments"),
    path("<uuid:pk>/", CollegeAdminAssessmentDetailView.as_view(), name="college-admin-assessment-detail"),
]
