"""Celery: išsiųstų deklaracijų būsenų tikrinimas (Sodra EDAS, VMI EDS) ir priminimai."""
import logging

from celery import shared_task

logger = logging.getLogger("docscanner_app")


@shared_task
def poll_submitted_declarations():
    """
    Periodiškai (rekomenduojama kas 10 min.): išsiųstos deklaracijos, kurioms atėjo laikas tikrinti būseną.
    Intervalai ilgėja (2 min. ... 6 val.), užklausos siunčiamos po vieną - žr. direct.poll().
    """
    from docscanner_app.payroll.declarations.direct import poll
    return poll()


@shared_task
def remind_due_declarations():
    from ..services import declarations_due_reminders
    return declarations_due_reminders()
