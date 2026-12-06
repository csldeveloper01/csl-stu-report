from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.accounts.views import SuperAdminManagementViewSet

router = DefaultRouter()
router.register("", SuperAdminManagementViewSet, basename="super-admin-management")

urlpatterns = [
    path("", include(router.urls)),
]
