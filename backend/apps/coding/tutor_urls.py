from django.urls import path

from apps.coding.views import (
    TutorBatchHolidayOverrideView,
    TutorBatchScheduleView,
    TutorCodingAcquireLockView,
    TutorCodingReleaseLockView,
    TutorCodingReviewView,
    TutorCodingSubmissionDetailView,
    TutorCodingSubmissionListView,
)

urlpatterns = [
    path("submissions/", TutorCodingSubmissionListView.as_view(), name="tutor-coding-submissions"),
    path("submissions/<uuid:pk>/", TutorCodingSubmissionDetailView.as_view(), name="tutor-coding-submission-detail"),
    path("submissions/<uuid:pk>/acquire-lock/", TutorCodingAcquireLockView.as_view(), name="tutor-coding-acquire-lock"),
    path("submissions/<uuid:pk>/release-lock/", TutorCodingReleaseLockView.as_view(), name="tutor-coding-release-lock"),
    path("submissions/<uuid:pk>/review/", TutorCodingReviewView.as_view(), name="tutor-coding-review"),
    path("schedules/", TutorBatchScheduleView.as_view(), name="tutor-coding-schedules"),
    path("overrides/", TutorBatchHolidayOverrideView.as_view(), name="tutor-coding-overrides"),
]
