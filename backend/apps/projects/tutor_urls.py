from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.projects.views import (
    TutorProjectAcquireLockView,
    TutorProjectAssignmentHistoryView,
    TutorProjectAssignmentListView,
    TutorProjectReleaseLockView,
    TutorProjectReviewView,
    TutorProjectViewSet,
)

router = DefaultRouter()
router.register(r"", TutorProjectViewSet, basename="tutor-projects")

urlpatterns = [
    path("assignments/", TutorProjectAssignmentListView.as_view(), name="tutor-project-assignments"),
    path("assignment-history/", TutorProjectAssignmentHistoryView.as_view(), name="tutor-project-assignment-history"),
    path("submissions/<uuid:pk>/acquire-lock/", TutorProjectAcquireLockView.as_view(), name="tutor-project-acquire-lock"),
    path("submissions/<uuid:pk>/release-lock/", TutorProjectReleaseLockView.as_view(), name="tutor-project-release-lock"),
    path("submissions/<uuid:pk>/review/", TutorProjectReviewView.as_view(), name="tutor-project-review"),
    path("", include(router.urls)),
]
