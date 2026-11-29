from django.urls import path
from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("projects/new/", views.create_project, name="create_project"),
    path("projects/<int:project_id>/review/", views.clip_review, name="clip_review"),
    path("projects/<int:project_id>/review/save/", views.save_clips, name="save_clips"),
    path("projects/<int:project_id>/review/manual/", views.add_manual_clip, name="add_manual_clip"),
    path("projects/<int:project_id>/clips/<int:clip_id>/remove/", views.remove_clip, name="remove_clip"),
    path("projects/<int:project_id>/clips/<int:clip_id>/reset/", views.reset_clip, name="reset_clip"),
    path("projects/<int:project_id>/processing/", views.processing, name="processing"),
    path("projects/<int:project_id>/status/", views.processing_status, name="processing_status"),
    path("projects/<int:project_id>/library/", views.clip_library, name="clip_library"),
    path("projects/<int:project_id>/clips/<int:clip_id>/<str:file_type>/download/", views.download_file, name="download_file"),
    path("projects/<int:project_id>/download-all/", views.download_all, name="download_all"),
    path("projects/<int:project_id>/delete/", views.delete_project, name="delete_project"),
]
