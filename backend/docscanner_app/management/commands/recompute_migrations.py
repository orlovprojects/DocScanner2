"""
Patvirtintų DU perėjimų perskaičiavimas dabartine analize.

    python manage.py recompute_migrations              # tik parodo, kas pasikeistų (nieko neišsaugo)
    python manage.py recompute_migrations --apply      # perskaičiuoja ir išsaugo
    python manage.py recompute_migrations --id 107 --apply
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Perskaičiuoti patvirtintus DU perėjimus dabartine analize"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="išsaugoti (be jo - tik peržiūra)")
        parser.add_argument("--id", type=int, action="append", help="tik šis perėjimas (galima kelis kartus)")

    def handle(self, *args, **opt):
        from docscanner_app.models import PayrollMigration
        from docscanner_app.payroll.migration.services import recompute_confirmed
        qs = PayrollMigration.objects.filter(status="confirmed").select_related("company").order_by("id")
        if opt["id"]:
            qs = qs.filter(id__in=opt["id"])
        stats = {"ok": 0, "skip": 0, "error": 0}
        for m in qs:
            r = recompute_confirmed(m, apply=opt["apply"])
            stats[r["status"]] += 1
            name = getattr(m.company, "name", "") or m.company_id
            if r["status"] != "ok":
                self.stdout.write(f"#{m.id} {name}: {r['status'].upper()} – {r.get('reason')}")
                continue
            b, a = r["before"], r["after"]
            line = f"#{m.id} {name}: neišmokėta {b['unpaid_total']} → {a['unpaid_total']} €"
            if r.get("review"):
                line += " | PATIKSLINTI: " + " / ".join(x["code"] for x in r["review"])
            self.stdout.write(line)
            for c in r.get("changes") or []:
                self.stdout.write(f"    {c}")
        mode = "IŠSAUGOTA" if opt["apply"] else "PERŽIŪRA (nieko neišsaugota, paleiskite su --apply)"
        self.stdout.write(self.style.SUCCESS(f"{mode}: ok {stats['ok']}, praleista {stats['skip']}, klaidų {stats['error']}"))
