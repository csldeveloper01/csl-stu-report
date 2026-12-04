from django.urls import path

from apps.coding.views import (
    StudentCodingCalendarView,
    StudentCodingDayView,
    StudentCodingHistoryView,
    StudentCodingSubmitView,
)

urlpatterns = [
    path("today/", StudentCodingDayView.as_view(), name="student-coding-day"),
    path("submit/", StudentCodingSubmitView.as_view(), name="student-coding-submit"),
    path("history/", StudentCodingHistoryView.as_view(), name="student-coding-history"),
    path("calendar/", StudentCodingCalendarView.as_view(), name="student-coding-calendar"),
]
