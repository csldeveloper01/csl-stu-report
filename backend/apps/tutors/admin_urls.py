from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.tutors.views import TutorManagementViewSet

router = DefaultRouter()
router.register(r"", TutorManagementViewSet, basename="admin-tutors")

urlpatterns = [
    path("", include(router.urls)),
]
