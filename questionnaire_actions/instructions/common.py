"""Helpers shared by the redirect instructions."""

from django.core.exceptions import ValidationError as DjangoValidationError

from care.action_evaluator.instruction_engine.resolvers import (
    resolve_encounter,
    resolve_patient,
)


def get_by_external_id(model, external_id):
    try:
        return model.objects.filter(external_id=external_id).first()
    except (ValueError, DjangoValidationError):
        return None


def redirect_subject(context):
    """The patient and encounter a redirect is for: from the submitted
    response on an encounter form, or the encounter itself for an
    "Encounters" configuration. The resolvers take either."""
    return resolve_patient(context), resolve_encounter(context)


def is_expression(value: str) -> bool:
    """A value inserted with Studio's (x) button: CARE fills it in on submit."""
    return value.startswith("{{") and value.endswith("}}")


def not_performed(message):
    return {"performed": False, "message": message}
