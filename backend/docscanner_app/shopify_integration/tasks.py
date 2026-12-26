from celery import shared_task


@shared_task(name="shopify_sync_task", soft_time_limit=3300, time_limit=3600)
def shopify_sync_task(sync_id):
    from .importer import run_sync

    run_sync(sync_id)
