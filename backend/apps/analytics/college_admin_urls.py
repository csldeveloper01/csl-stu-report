from django.urls import path

from apps.analytics.views import (
    CollegeAdminBatchListView,
    CollegeAdminCodingAnalyticsView,
    CollegeAdminCourseAnalyticsView,
    CollegeAdminDepartmentListView,
    CollegeAdminOverviewView,
    CollegeAdminProjectAnalyticsView,
    CollegeAdminReportsView,
    CollegeAdminStudentDetailView,
    CollegeAdminStudentListView,
)

urlpatterns = [
    path("overview/", CollegeAdminOverviewView.as_view(), name="college-admin-overview"),
    path("departments/", CollegeAdminDepartmentListView.as_view(), name="college-admin-departments"),
    path("batches/", CollegeAdminBatchListView.as_view(), name="college-admin-batches"),
    path("students/", CollegeAdminStudentListView.as_view(), name="college-admin-students"),
    path("students/<uuid:student_id>/", CollegeAdminStudentDetailView.as_view(), name="college-admin-student-detail"),
    path("analytics/coding/", CollegeAdminCodingAnalyticsView.as_view(), name="college-admin-coding-analytics"),
    path("analytics/courses/", CollegeAdminCourseAnalyticsView.as_view(), name="college-admin-course-analytics"),
    path("analytics/projects/", CollegeAdminProjectAnalyticsView.as_view(), name="college-admin-project-analytics"),
    path("reports/", CollegeAdminReportsView.as_view(), name="college-admin-reports"),
]
