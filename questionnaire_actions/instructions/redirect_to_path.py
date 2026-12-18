import re

from pydantic import BaseModel, Field
from rest_framework.exceptions import ValidationError

from care.action_evaluator.context_engine.contexts.core import EncounterContext
from care.action_evaluator.instruction_engine.base import (
    BaseInstruction,
    InstructionType,
)

from questionnaire_actions.instructions.common import (
    is_expression,
    not_performed,
    redirect_subject,
)


class RedirectToPathInput(BaseModel):
    path: str = Field(
        title="Path",
        # Studio does not wrap long words in descriptions, so no example path.
        description="A CARE path starting with /. :facilityId, :patientId, :encounterId and :accountId are filled in.",
    )


class RedirectToPathOutput(BaseModel):
    performed: bool
    path: str | None = None
    # Set only when the page is not opened: CARE shows any result that has a
    # message as a toast.
    message: str | None = None


# ":name" as a whole path segment, as in CARE's route patterns, or as a whole
# query value (?patient_filter=:patientId).
PATH_PLACEHOLDERS = ("facilityId", "patientId", "encounterId", "accountId")
_PLACEHOLDER_PATTERN = re.compile(r"(?<=[/=]):([A-Za-z_][A-Za-z0-9_]*)(?=[/?#&]|$)")
_FORBIDDEN_CHARACTERS = re.compile(r"[\s\\\x00-\x1f\x7f]")


def path_problem(path: str) -> str | None:
    """Why `path` is not a CARE path this action may open, or None if it is.
    Web addresses, `javascript:` and `//host` (another site) are refused."""
    if not path:
        return "Enter the path to open"
    if _FORBIDDEN_CHARACTERS.search(path):
        return "The path cannot contain spaces or backslashes"
    if path.lower().startswith("http"):
        return "Web addresses are not allowed. Enter a CARE path starting with /"
    if not path.startswith("/") or path.startswith("//"):
        return "Enter a CARE path starting with a single /"
    if "{" in path or "}" in path:
        return "Write placeholders as :facilityId, :patientId, :encounterId or :accountId, without { }"
    unknown = sorted(set(_PLACEHOLDER_PATTERN.findall(path)) - set(PATH_PLACEHOLDERS))
    if unknown:
        names = ", ".join(f":{name}" for name in unknown)
        return f"Unknown placeholder {names}. Use :facilityId, :patientId, :encounterId or :accountId"
    return None


def placeholders_in(path: str) -> set[str]:
    return set(_PLACEHOLDER_PATTERN.findall(path))


def open_account(encounter):
    """The patient's newest active, open account in the encounter's facility,
    the one CARE's own Account button opens."""
    from care.emr.models.account import Account
    from care.emr.resources.account.spec import (
        AccountBillingStatusOptions,
        AccountStatusOptions,
    )

    return (
        Account.objects.filter(
            patient=encounter.patient,
            facility=encounter.facility,
            status=AccountStatusOptions.active.value,
            billing_status=AccountBillingStatusOptions.open.value,
        )
        .order_by("-created_date")
        .first()
    )


def fill_path(path: str, values: dict[str, str | None]) -> str | None:
    """`path` with its placeholders filled in, or None when one has no value."""
    missing = [
        name for name in _PLACEHOLDER_PATTERN.findall(path) if not values.get(name)
    ]
    if missing:
        return None
    return _PLACEHOLDER_PATTERN.sub(lambda match: values[match.group(1)], path)


class RedirectToPathInstruction(BaseInstruction):
    """Open a CARE page once the form is saved. The path is plain text;
    :facilityId, :patientId and :encounterId are filled in from the
    encounter, and :accountId with the patient's open account in the
    encounter's facility."""

    slug = "redirect_to_path"
    # Acts on the encounter, so Studio offers it on encounter questionnaires
    # (through the response's encounter) and the Actions page offers it for
    # "Encounters" configurations.
    context = EncounterContext
    instruction_type = InstructionType.REDIRECT
    input_schema = RedirectToPathInput
    output_schema = RedirectToPathOutput

    def evaluate(self):
        try:
            params = RedirectToPathInput.model_validate(self.inputs)
        except ValueError:
            return not_performed("The redirect is not configured correctly")
        path = params.path.strip()
        if problem := path_problem(path):
            return not_performed(f"The page was not opened: {problem}")
        patient, encounter = redirect_subject(self.context)
        if patient is None:
            return not_performed("No patient to redirect for")
        needed = placeholders_in(path)
        if needed & {"facilityId", "encounterId", "accountId"} and encounter is None:
            return not_performed(
                "The page was not opened: there is no encounter to fill in the path from"
            )
        account = open_account(encounter) if "accountId" in needed else None
        if "accountId" in needed and account is None:
            return not_performed(
                "The page was not opened: the patient has no open account in this facility"
            )
        filled = fill_path(
            path,
            {
                "facilityId": str(encounter.facility.external_id)
                if encounter and encounter.facility_id
                else None,
                "patientId": str(patient.external_id),
                "encounterId": str(encounter.external_id) if encounter else None,
                "accountId": str(account.external_id) if account else None,
            },
        )
        if filled is None:
            return not_performed(
                "The page was not opened: there is no encounter to fill in the path from"
            )
        return {"performed": True, "path": filled}

    @classmethod
    def authorize(cls, request, user, params: dict) -> bool:
        try:
            parsed = RedirectToPathInput.model_validate(params)
        except ValueError as e:
            raise ValidationError("Enter the path to open") from e
        path = parsed.path.strip()
        # An answer inserted with Studio's (x) button is only known at submit
        # time, and checked then.
        if not is_expression(path) and (problem := path_problem(path)):
            raise ValidationError(problem)
        return True
