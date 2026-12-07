from django.urls import path

from apps.imports.views import (
    ImportConfirmView,
    ImportDetailView,
    ImportErrorReportCsvView,
    ImportHistoryListView,
    ImportParseView,
    ImportRetryView,
    ImportSampleXlsxView,
    ImportSelectSheetView,
    ImportValidateView,
)

urlpatterns = [
    path("imports/", ImportHistoryListView.as_view(), name="admin-import-history"),
    path("imports/sample-xlsx/", ImportSampleXlsxView.as_view(), name="admin-import-sample-xlsx"),
    path("imports/parse/", ImportParseView.as_view(), name="admin-import-parse"),
    path("imports/<uuid:pk>/", ImportDetailView.as_view(), name="admin-import-detail"),
    path("imports/<uuid:pk>/select-sheet/", ImportSelectSheetView.as_view(), name="admin-import-select-sheet"),
    path("imports/<uuid:pk>/validate/", ImportValidateView.as_view(), name="admin-import-validate"),
    path("imports/<uuid:pk>/confirm/", ImportConfirmView.as_view(), name="admin-import-confirm"),
    path("imports/<uuid:pk>/retry/", ImportRetryView.as_view(), name="admin-import-retry"),
    path("imports/<uuid:pk>/errors-csv/", ImportErrorReportCsvView.as_view(), name="admin-import-errors-csv"),
]
