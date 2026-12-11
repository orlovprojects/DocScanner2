"""
DU admin: perėjimų derinimas (tik superuser).
  GET  admin/du/migrations/                 - visi perėjimai + patikrinimai (iš išsaugotos analizės)
  POST admin/du/migrations/<id>/dry-run/    - perskaičiuoti dabartiniu kodu ir parodyti skirtumus (nieko neišsaugo)
  GET  admin/du/migrations/<id>/bundle/     - visi failai + summary.json + people.json (ZIP)
  POST admin/du/migrations/<id>/recompute/  - patvirtintą perskaičiuoti dabartine analize ({"apply": true} - išsaugoti)
"""
import logging

from django.http import HttpResponse
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

logger = logging.getLogger("docscanner_app")


def _forbidden():
    return Response({"detail": "Not authorized"}, status=status.HTTP_403_FORBIDDEN)


def _get(pk):
    from docscanner_app.models import PayrollMigration
    return PayrollMigration.objects.select_related("company").filter(pk=pk).first()


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def admin_du_migrations(request):
    if not request.user.is_superuser:
        return _forbidden()
    from .migration.debug import list_rows
    return Response(list_rows())


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def admin_du_migration_dry_run(request, pk):
    if not request.user.is_superuser:
        return _forbidden()
    from .migration.debug import dry_run
    m = _get(pk)
    if m is None:
        return Response({"detail": "Nerasta"}, status=404)
    return Response(dry_run(m))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def admin_du_migration_bundle(request, pk):
    if not request.user.is_superuser:
        return _forbidden()
    from .migration.debug import bundle
    m = _get(pk)
    if m is None:
        return Response({"detail": "Nerasta"}, status=404)
    resp = HttpResponse(bundle(m), content_type="application/zip")
    code = m.company.company_code or m.company_id
    resp["Content-Disposition"] = f'attachment; filename="perejimas_{code}_{m.id}.zip"'
    return resp


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def admin_du_migration_recompute(request, pk):
    if not request.user.is_superuser:
        return _forbidden()
    from .migration.services import recompute_confirmed
    m = _get(pk)
    if m is None:
        return Response({"detail": "Nerasta"}, status=404)
    res = recompute_confirmed(m, apply=bool(request.data.get("apply")))
    res.get("before", {}).pop("people", None)
    res.get("after", {}).pop("people", None)
    return Response(res)
