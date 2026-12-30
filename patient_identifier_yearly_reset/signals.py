from django.db import transaction
from django.db.models.signals import pre_save
from django.dispatch import receiver
from django.utils import timezone

from care.emr.models.patient import PatientIdentifier, PatientIdentifierConfig
from care.emr.resources.patient_identifier.default_expression_evaluator import (
    evaluate_patient_default_expression,
)
from care.emr.utils.expression_evaluator import evaluate_expression

# CARE finishes its own 2026 series, so numbers it already issued are not repeated.
FIRST_YEAR = 2027


@receiver(pre_save, sender=PatientIdentifier, dispatch_uid="hmis_uhid_yearly_reset")
def assign_yearly_uhid(sender, instance, **kwargs):
    uhid_format = instance.config.config.get("default_value") or ""
    if instance.pk or "current_year" not in uhid_format or "patient_count" not in uhid_format:
        return
    year = timezone.localdate().year
    if year < FIRST_YEAR:
        return
    # A UHID typed by staff differs from the one CARE generates and is kept.
    if instance.value != evaluate_patient_default_expression(instance.config, uhid_format):
        return
    instance.value = next_uhid(instance.config, uhid_format, year)


def next_uhid(config, uhid_format, year):
    with transaction.atomic():
        config = PatientIdentifierConfig.objects.select_for_update(no_key=True).get(id=config.id)
        counter = config.meta.get("uhid_counter", {"year": 0})
        if counter["year"] < year:
            counter = {"year": year, "last_number": 0}
        while True:
            counter["last_number"] += 1
            uhid = evaluate_expression(
                uhid_format,
                {
                    "patient_count": counter["last_number"],
                    "current_year_yyyy": counter["year"],
                    "current_year_yy": counter["year"] % 100,
                },
            )
            if not PatientIdentifier.objects.filter(config=config, value=uhid).exists():
                config.meta["uhid_counter"] = counter
                PatientIdentifierConfig.objects.filter(id=config.id).update(meta=config.meta)
                return uhid
