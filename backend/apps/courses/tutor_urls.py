from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.courses.views import (
    TutorBatchCourseCompletionDetailView,
    TutorBatchCourseCompletionListView,
    TutorBatchTopicApproveView,
    TutorCourseCompletionAcquireLockView,
    TutorCourseCompletionDetailView,
    TutorCourseCompletionListView,
    TutorCourseCompletionReleaseLockView,
    TutorCourseCompletionReviewView,
    TutorCourseViewSet,
    TutorTopicAcquireLockView,
    TutorTopicApprovalListView,
    TutorTopicApprovalReviewView,
    TutorTopicReleaseLockView,
)

router = DefaultRouter()
router.register(r"", TutorCourseViewSet, basename="tutor-courses")

urlpatterns = [
    path("approvals/", TutorTopicApprovalListView.as_view(), name="tutor-course-approvals"),
    path("approvals/<uuid:pk>/acquire-lock/", TutorTopicAcquireLockView.as_view(), name="tutor-topic-acquire-lock"),
    path("approvals/<uuid:pk>/release-lock/", TutorTopicReleaseLockView.as_view(), name="tutor-topic-release-lock"),
    path("approvals/<uuid:pk>/review/", TutorTopicApprovalReviewView.as_view(), name="tutor-topic-review"),
    path("batch-completions/", TutorBatchCourseCompletionListView.as_view(), name="tutor-batch-course-completions"),
    path(
        "batch-completions/<uuid:assignment_id>/",
        TutorBatchCourseCompletionDetailView.as_view(),
        name="tutor-batch-course-completion-detail",
    ),
    path(
        "batch-completions/<uuid:assignment_id>/topics/<uuid:topic_id>/approve/",
        TutorBatchTopicApproveView.as_view(),
        name="tutor-batch-topic-approve",
    ),
    path("completions/", TutorCourseCompletionListView.as_view(), name="tutor-course-completions"),
    path("completions/<uuid:pk>/", TutorCourseCompletionDetailView.as_view(), name="tutor-course-completion-detail"),
    path("completions/<uuid:pk>/acquire-lock/", TutorCourseCompletionAcquireLockView.as_view(), name="tutor-course-completion-acquire-lock"),
    path("completions/<uuid:pk>/release-lock/", TutorCourseCompletionReleaseLockView.as_view(), name="tutor-course-completion-release-lock"),
    path("completions/<uuid:pk>/review/", TutorCourseCompletionReviewView.as_view(), name="tutor-course-completion-review"),
    path("", include(router.urls)),
]
