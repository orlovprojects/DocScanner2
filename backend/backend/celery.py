from __future__ import absolute_import, unicode_literals
import os
from celery import Celery
from celery.schedules import crontab

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'backend.settings')

app = Celery('backend')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()

# Важно! Таймзона должна быть явно задана:
app.conf.timezone = 'Europe/Vilnius'
app.conf.enable_utc = False


app.conf.beat_schedule = {
    'fetch-currency-rates-every-morning': {
        'task': 'docscanner_app.tasks.fetch_daily_currency_rates',
        'schedule': crontab(hour=13, minute=0),
    },
    'cloud-fallback-poll': {
        'task': 'docscanner_app.tasks.fallback_poll_all',
        'schedule': crontab(minute=0, hour='*/2'),
    },
    'cloud-renew-gdrive-watches': {
        'task': 'docscanner_app.tasks.renew_gdrive_watches',
        'schedule': crontab(minute=0, hour='*/12'),
    },
    "process-recurring-invoices": {
        "task": "process_recurring_invoices",
        "schedule": crontab(hour=8, minute=55),
    },
    "fixed-assets-monthly-depreciation": {
        "task": "fixed_assets.register_monthly_depreciation",
        "schedule": crontab(day_of_month=1, hour=4, minute=0),
    },
    "send-payment-reminders": {
        "task": "send_payment_reminders",
        "schedule": crontab(hour=9, minute=30),
    },
    'monitor-stuck-sessions': {
        'task': 'docscanner_app.tasks.monitor_stuck_sessions',
        'schedule': crontab(minute='*/15'),
    },
    'sync-lt-companies-weekly': {
        'task': 'docscanner_app.tasks.sync_lt_companies_weekly',
        'schedule': crontab(hour=5, minute=0, day_of_week=1),
    },
    'send-onboarding-emails': {
        'task': 'docscanner_app.tasks.send_onboarding_emails',
        'schedule': crontab(hour=10, minute=0, day_of_week='1-5'),
    },
    'send-trial-expired-emails': {
        'task': 'docscanner_app.tasks.send_trial_expired_emails',
        'schedule': crontab(hour=10, minute=15, day_of_week='1-5'),
    },
    "cleanup-vat-check-cache": {
        "task": "docscanner_app.tasks.cleanup_vat_check_cache",
        "schedule": crontab(minute=30, hour=4),
    },
    "check-sodra-form-versions": {
        "task": "docscanner_app.payroll.form_versions.check_sodra_form_versions",
        "schedule": crontab(hour=6, minute=0, day_of_week=1),
    },
    "sync-sodra-codes-weekly": {
        "task": "docscanner_app.services.sync_lt_companies.sync_sodra_codes_weekly",
        "schedule": crontab(hour=9, minute=0, day_of_week=1),
    },
    "poll-submitted-declarations": {
        "task": "docscanner_app.payroll.declarations.tasks.poll_submitted_declarations",
        "schedule": crontab(minute="*/10"),
    },
    "auto-draft-rosters": {
        "task": "docscanner_app.payroll.roster.tasks.auto_draft_rosters",
        "schedule": crontab(hour=6, minute=30),
    },
    "remind-due-declarations": {
        "task": "docscanner_app.payroll.declarations.tasks.remind_due_declarations",
        "schedule": crontab(hour=8, minute=0),
    },
    "du-plano-darbuotoju-kiekis": {
        "task": "docscanner_app.payroll.billing.sync_payroll_subscriptions",
        "schedule": crontab(hour=3, minute=0),
    },
}




# from __future__ import absolute_import, unicode_literals
# import os
# from celery import Celery
# import django

# # 1. Устанавливаем переменную окружения до всего остального!
# os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'backend.settings')

# # 2. (Важно!) Инициализируем Django вручную для подгрузки настроек ДО логирования
# django.setup()

# # 3. Только теперь можно брать LOGGING из настроек Django
# from django.conf import settings
# import logging.config

# # 4. Настроим логирование (это подтянет file/console/handlers из settings)
# logging.config.dictConfig(settings.LOGGING)

# # 5. Создаём экземпляр Celery
# app = Celery('backend')

# # 6. Настраиваем Celery с использованием Django настроек
# app.config_from_object('django.conf:settings', namespace='CELERY')

# # 7. Автоматически обнаруживаем задачи
# app.autodiscover_tasks()