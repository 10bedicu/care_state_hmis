from celery import current_app, shared_task
from celery.schedules import crontab
from django.utils import timezone

from care.emr.models.patient import PatientIdentifier, PatientIdentifierConfig


@shared_task
def restart_uhid_count():
    # CARE's current_year is UTC and changes at 05:30 IST, so the format gets the year itself.
    year = timezone.localdate().year
    for config in PatientIdentifierConfig.objects.filter(status="active", config__display="UHID", config__default_value__icontains="patient_count"):
        four_digit_year = config.config["default_value"].startswith(("f'20", "f'{current_year_yyyy}"))
        prefix = year if four_digit_year else year % 100
        issued = PatientIdentifier.objects.filter(config=config)
        count = issued.count()
        # Restarting after the first UHID of the year would repeat numbers.
        if issued.filter(value__regex=rf"^{prefix}\d{{7,}}$").exists():
            continue
        config.config["default_value"] = f"f'{prefix}{{patient_count - {count} + 1:07d}}'"
        config.save(update_fields=["config", "modified_date"])


@current_app.on_after_finalize.connect
def setup_periodic_tasks(sender, **kwargs):
    sender.add_periodic_task(
        crontab(minute=0, hour=0, day_of_month=1, month_of_year=1),
        restart_uhid_count.s(),
        name="restart_uhid_count_every_year",
    )
