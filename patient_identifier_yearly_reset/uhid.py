from django.db import transaction
from django.utils import timezone

from care.emr.models.patient import PatientIdentifier, PatientIdentifierConfig
from care.emr.resources.patient_identifier.default_expression_evaluator import (
    evaluate_patient_default_expression as care_uhid,
)
from care.emr.utils.expression_evaluator import evaluate_expression

# CARE finishes its own 2026 series, so numbers it already issued are not repeated.
FIRST_YEAR = 2027


def yearly_uhid(config, uhid_format):
    # care_now() is UTC, so its year changes at 05:30 IST.
    year = timezone.localdate().year
    if year < FIRST_YEAR or "current_year" not in uhid_format or "patient_count" not in uhid_format:
        return care_uhid(config, uhid_format)
    return next_uhid(config, uhid_format, year)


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
