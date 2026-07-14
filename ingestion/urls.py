from django.urls import path

from . import views

urlpatterns = [
    path(
        "stores/<int:store_id>/uploads/",
        views.UploadListCreateView.as_view(),
        name="uploads",
    ),
    path(
        "stores/<int:store_id>/uploads/<int:upload_id>/",
        views.UploadDetailView.as_view(),
        name="upload-detail",
    ),
    path(
        "stores/<int:store_id>/uploads/<int:upload_id>/mapping/",
        views.UploadMappingView.as_view(),
        name="upload-mapping",
    ),
    path(
        "stores/<int:store_id>/uploads/<int:upload_id>/errors/",
        views.UploadErrorReportView.as_view(),
        name="upload-errors",
    ),
]
