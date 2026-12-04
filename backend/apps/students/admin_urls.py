from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.students.views import StudentManagementViewSet

router = DefaultRouter()
router.register(r"", StudentManagementViewSet, basename="admin-students")

urlpatterns = [
    path("", include(router.urls)),
]
