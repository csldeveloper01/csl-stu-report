from django.urls import path

from apps.courses.views import (
    StudentCourseCompletionRequestView,
    StudentCourseDetailView,
    StudentCourseListView,
    StudentTopicCompleteRequestView,
)

urlpatterns = [
    path("", StudentCourseListView.as_view(), name="student-courses"),
    path("<uuid:assignment_id>/", StudentCourseDetailView.as_view(), name="student-course-detail"),
    path(
        "<uuid:assignment_id>/request-completion/",
        StudentCourseCompletionRequestView.as_view(),
        name="student-course-request-completion",
    ),
    path(
        "<uuid:assignment_id>/topics/<uuid:topic_id>/complete/",
        StudentTopicCompleteRequestView.as_view(),
        name="student-topic-complete",
    ),
]
