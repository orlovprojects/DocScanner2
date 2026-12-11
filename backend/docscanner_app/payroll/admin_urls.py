from django.urls import path

from . import admin_views as v
from . import admin_migrations as mig

# įtraukti po API prefiksu: path("admin/du/", include("docscanner_app.payroll.admin_urls"))
urlpatterns = [
    path("whoami/", v.admin_du_whoami),
    path("users/", v.admin_du_users),
    path("companies/", v.admin_du_companies),
    path("stats/", v.admin_du_stats),
    path("errors/", v.admin_du_errors),
    path("uploads/", v.admin_du_uploads),
    path("uploads/<int:pk>/download/", v.admin_du_upload_download),
    path("uploads/<int:pk>/reparse/", v.admin_du_upload_reparse),
    path("migrations/", mig.admin_du_migrations),
    path("migrations/<int:pk>/dry-run/", mig.admin_du_migration_dry_run),
    path("migrations/<int:pk>/bundle/", mig.admin_du_migration_bundle),
    path("migrations/<int:pk>/recompute/", mig.admin_du_migration_recompute),
]
