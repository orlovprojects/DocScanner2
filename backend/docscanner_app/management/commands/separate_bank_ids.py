"""
Įplaukų ir išlaidų lentelės numeruojamos atskirai, todėl jų id gali sutapti,
o banko operacijų API operaciją randa tik pagal id.

Komanda prie visų išlaidų id prideda 1 000 000 000, naujos numeruojamos toliau nuo ten.

    python manage.py separate_bank_ids            # tik parodo
    python manage.py separate_bank_ids --apply    # pakeičia
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from docscanner_app.models import IncomingTransaction, OutgoingTransaction

START = 1_000_000_000


class Command(BaseCommand):
    help = "Atskiria įplaukų ir išlaidų id"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        if connection.vendor != "postgresql":
            raise CommandError("Reikia PostgreSQL")

        table = connection.ops.quote_name(OutgoingTransaction._meta.db_table)
        with transaction.atomic(), connection.cursor() as cur:
            if options["apply"]:
                cur.execute(f"LOCK TABLE {table} IN SHARE ROW EXCLUSIVE MODE")

            ids = sorted(
                set(IncomingTransaction.objects.values_list("id", flat=True))
                & set(OutgoingTransaction.objects.values_list("id", flat=True))
            )
            same_company = 0
            for pk in ids:
                out = OutgoingTransaction.objects.get(pk=pk)
                inc = IncomingTransaction.objects.get(pk=pk)
                if out.company_profile_id != inc.company_profile_id:
                    continue
                same_company += 1
                self.stdout.write(f"\nid {pk}, įmonė {out.company_profile_id}")
                for name, t in (("išlaida", out), ("įplauka", inc)):
                    self.stdout.write(
                        f"  {name}: {t.transaction_date} {t.amount} {t.currency} | {t.counterparty_name[:40]} | "
                        f"{t.match_status} | {t.transaction_category or '-'} | {t.matched_document_number or '-'} | "
                        f"pakeista {t.updated_at:%Y-%m-%d %H:%M}"
                    )
            self.stdout.write(f"\nSutampa id: {len(ids)}, iš jų toje pačioje įmonėje: {same_company}")

            if not options["apply"]:
                self.stdout.write("Niekas nepakeista. Pakeisti: --apply")
                return

            relations = OutgoingTransaction._meta.related_objects
            if any(r.many_to_many for r in relations):
                raise CommandError("Rastas ManyToMany ryšys, komanda jo nepalaiko")

            # Django FK yra DEFERRABLE INITIALLY DEFERRED: tikrinami tik transakcijos pabaigoje
            cur.execute(f"UPDATE {table} SET id = id + %s WHERE id < %s", [START, START])
            moved = cur.rowcount
            for rel in relations:
                rel_table = connection.ops.quote_name(rel.related_model._meta.db_table)
                column = connection.ops.quote_name(rel.field.column)
                cur.execute(
                    f"UPDATE {rel_table} SET {column} = {column} + %s WHERE {column} < %s", [START, START],
                )
            cur.execute(f"SELECT COALESCE(MAX(id), 0) FROM {table}")
            last = max(cur.fetchone()[0], START)
            cur.execute("SELECT setval(pg_get_serial_sequence(%s, 'id'), %s)", [table, last])
        self.stdout.write(self.style.SUCCESS(f"Perkelta išlaidų: {moved}. Naujų id prasideda nuo {last + 1}"))
