from django.urls import path

from apps.assessments.views import (
    TutorAssessmentDetailView,
    TutorAssessmentImportConfirmView,
    TutorAssessmentImportParseView,
    TutorAssessmentListCreateView,
    TutorAssessmentResultUpsertView,
    TutorAssessmentSampleCsvView,
)

urlpatterns = [
    path("", TutorAssessmentListCreateView.as_view(), name="tutor-assessments"),
    path("sample-csv/", TutorAssessmentSampleCsvView.as_view(), name="tutor-assessments-sample-csv"),
    path("<uuid:pk>/", TutorAssessmentDetailView.as_view(), name="tutor-assessment-detail"),
    path("<uuid:pk>/import-parse/", TutorAssessmentImportParseView.as_view(), name="tutor-assessment-import-parse"),
    path("<uuid:pk>/import-confirm/", TutorAssessmentImportConfirmView.as_view(), name="tutor-assessment-import-confirm"),
    path("<uuid:pk>/results/", TutorAssessmentResultUpsertView.as_view(), name="tutor-assessment-result-upsert"),
]
