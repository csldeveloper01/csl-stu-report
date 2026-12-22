from django.urls import path

from apps.coding.views import (
    TutorBatchHolidayOverrideView,
    TutorBatchProblemConfirmView,
    TutorBatchProblemParseView,
    TutorBatchProblemPoolView,
    TutorBatchProblemSampleCsvView,
    TutorBatchProblemSampleXlsxView,
    TutorBatchScheduleView,
    TutorCodingAcquireLockView,
    TutorCodingBulkApproveView,
    TutorCodingReleaseLockView,
    TutorCodingReviewView,
    TutorCodingSubmissionDetailView,
    TutorCodingSubmissionListView,
)

urlpatterns = [
    path("submissions/", TutorCodingSubmissionListView.as_view(), name="tutor-coding-submissions"),
    path("submissions/bulk-approve/", TutorCodingBulkApproveView.as_view(), name="tutor-coding-bulk-approve"),
    path("submissions/<uuid:pk>/", TutorCodingSubmissionDetailView.as_view(), name="tutor-coding-submission-detail"),
    path("submissions/<uuid:pk>/acquire-lock/", TutorCodingAcquireLockView.as_view(), name="tutor-coding-acquire-lock"),
    path("submissions/<uuid:pk>/release-lock/", TutorCodingReleaseLockView.as_view(), name="tutor-coding-release-lock"),
    path("submissions/<uuid:pk>/review/", TutorCodingReviewView.as_view(), name="tutor-coding-review"),
    path("schedules/", TutorBatchScheduleView.as_view(), name="tutor-coding-schedules"),
    path("overrides/", TutorBatchHolidayOverrideView.as_view(), name="tutor-coding-overrides"),
    path("problem-pool/sample-csv/", TutorBatchProblemSampleCsvView.as_view(), name="tutor-problem-sample-csv"),
    path("problem-pool/sample-xlsx/", TutorBatchProblemSampleXlsxView.as_view(), name="tutor-problem-sample-xlsx"),
    path("batches/<uuid:batch_id>/pool/", TutorBatchProblemPoolView.as_view(), name="tutor-batch-problem-pool"),
    path("batches/<uuid:batch_id>/pool/parse/", TutorBatchProblemParseView.as_view(), name="tutor-batch-problem-parse"),
    path("batches/<uuid:batch_id>/pool/confirm/", TutorBatchProblemConfirmView.as_view(), name="tutor-batch-problem-confirm"),
]
