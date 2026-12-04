from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.organisations.views import BatchViewSet, CollegeViewSet, DepartmentViewSet

router = DefaultRouter()
router.register(r"colleges", CollegeViewSet, basename="colleges")
router.register(r"departments", DepartmentViewSet, basename="departments")
router.register(r"batches", BatchViewSet, basename="batches")

urlpatterns = [
    path("", include(router.urls)),
]
