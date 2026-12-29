from django.urls import path

from . import views

urlpatterns = [
    path("app/session/", views.app_session),
    path("webhooks/", views.webhook),
    path("link/", views.link_store),
    path("etsy/", views.etsy_create),
    path("woo/connect/", views.woo_connect),
    path("woo/callback/", views.woo_callback),
    path("woo/finish/", views.woo_finish),
    path("stores/<int:pk>/upload/", views.etsy_upload),
    path("stores/", views.store_list),
    path("stores/<int:pk>/", views.store_detail),
    path("stores/<int:pk>/preview/", views.sync_preview),
    path("stores/<int:pk>/recalc-preview/", views.recalc_preview),
    path("stores/<int:pk>/sync/", views.sync_start),
    path("stores/<int:pk>/sync/<int:sync_id>/", views.sync_status),
    path("stores/<int:pk>/syncs/", views.sync_list),
    path("stores/<int:pk>/documents/", views.document_list),
    path("stores/<int:pk>/documents/<int:doc_id>/skip/", views.document_skip),
]
