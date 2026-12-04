from django.urls import path

from apps.tutors.views import (
    TutorBatchListView,
    TutorDashboardView,
    TutorReviewsHubView,
    TutorStudentDetailView,
    TutorStudentListView,
)

urlpatterns = [
    path("dashboard/", TutorDashboardView.as_view(), name="tutor-dashboard"),
    path("batches/", TutorBatchListView.as_view(), name="tutor-batches"),
    path("students/", TutorStudentListView.as_view(), name="tutor-students"),
    path("students/<uuid:student_id>/", TutorStudentDetailView.as_view(), name="tutor-student-detail"),
    path("reviews/", TutorReviewsHubView.as_view(), name="tutor-reviews-hub"),
]
