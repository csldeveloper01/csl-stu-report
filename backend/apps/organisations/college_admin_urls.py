from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.organisations.views import CollegeAdminManagementViewSet

router = DefaultRouter()
router.register(r"", CollegeAdminManagementViewSet, basename="admin-college-admins")

urlpatterns = [
    path("", include(router.urls)),
]
