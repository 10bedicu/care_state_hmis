from enum import Enum

from django.core.exceptions import ValidationError as DjangoValidationError
from pydantic import UUID4, BaseModel, Field
from rest_framework.exceptions import ValidationError

from care.action_evaluator.context_engine.contexts.core import (
    EncounterQuestionnaireContext,
)
from care.action_evaluator.instruction_engine.base import (
    BaseInstruction,
    InstructionType,
)
from care.action_evaluator.instruction_engine.resolvers import (
    resolve_encounter,
    resolve_patient,
)
from care.security.authorization.base import AuthorizationController


class RedirectDestination(str, Enum):
    questionnaire = "questionnaire"
    report = "report"
    patient = "patient"
    encounter = "encounter"


class PatientPage(str, Enum):
    updates = "updates"
    demography = "demography"
    appointments = "appointments"
    encounters = "encounters"
    notes = "notes"
    files = "files"
    accounts = "accounts"
    clinical_history = "clinical_history"


class EncounterPage(str, Enum):
    updates = "updates"
    medicines = "medicines"
    notes = "notes"
    files = "files"
    service_requests = "service_requests"


def _show_when(destination: RedirectDestination) -> dict:
    return {"x-care-show-when": {"destination": destination.value}}


class RedirectInput(BaseModel):
    destination: RedirectDestination = Field(
        title="Go to",
        description="Where the submitter is taken after the form is saved.",
    )
    questionnaire: UUID4 | None = Field(
        default=None,
        title="Questionnaire",
        description="Opened for the same patient, and encounter when there is one.",
        json_schema_extra={
            "x-care-picker": "questionnaire",
            **_show_when(RedirectDestination.questionnaire),
        },
    )
    template: UUID4 | None = Field(
        default=None,
        title="Report template",
        description="The report generated from this template is opened.",
        json_schema_extra={
            "x-care-picker": "report_template",
            **_show_when(RedirectDestination.report),
        },
    )
    patient_page: PatientPage | None = Field(
        default=None,
        title="Patient page",
        json_schema_extra=_show_when(RedirectDestination.patient),
    )
    encounter_page: EncounterPage | None = Field(
        default=None,
        title="Encounter page",
        json_schema_extra=_show_when(RedirectDestination.encounter),
    )


class RedirectOutput(BaseModel):
    performed: bool
    destination: RedirectDestination | None = None
    patient: UUID4 | None = None
    encounter: UUID4 | None = None
    facility: UUID4 | None = None
    questionnaire: dict | None = None
    template: dict | None = None
    page: str | None = None
    message: str


def _get_by_external_id(model, external_id):
    try:
        return model.objects.filter(external_id=external_id).first()
    except (ValueError, DjangoValidationError):
        return None


def _can_read_questionnaire(user, questionnaire) -> bool:
    """The access rules `QuestionnaireViewSet.authorize_retrieve` applies, so
    a redirect never names a questionnaire the user could not open."""
    from care.emr.resources.questionnaire.spec import QuestionnaireAuthContext

    auth_context = questionnaire.auth_context
    if auth_context == QuestionnaireAuthContext.facility.value:
        return AuthorizationController.call(
            "can_access_facility_questionnaire",
            user,
            questionnaire.facility,
            questionnaire,
            read_only=True,
        )
    if auth_context == QuestionnaireAuthContext.facility_organization.value:
        return AuthorizationController.call(
            "can_access_facility_organization_questionnaire",
            user,
            questionnaire.facility_organization,
            read_only=True,
        )
    if auth_context == QuestionnaireAuthContext.user.value:
        return AuthorizationController.call(
            "can_access_user_questionnaire_in_faciltiy",
            user,
            questionnaire.facility,
            read_only=True,
        )
    return True


def _template_subject_model(template):
    # Importing the package registers the report contexts.
    import care.emr.reports.context_builder  # noqa: F401
    from care.emr.reports.context_builder.data_point_registry import (
        DataPointRegistry,
    )

    context = DataPointRegistry.get(template.context)
    return getattr(context, "__associating_model__", None) if context else None


class RedirectInstruction(BaseInstruction):
    """Send the submitter to another screen — another questionnaire, a
    report, or a patient/encounter page — once the form is saved. The
    backend only resolves and checks the destination; the frontend owns the
    route it maps to."""

    slug = "redirect"
    context = EncounterQuestionnaireContext
    instruction_type = InstructionType.REDIRECT
    input_schema = RedirectInput
    output_schema = RedirectOutput

    def not_performed(self, message, destination=None):
        return {
            "performed": False,
            "destination": destination,
            "message": message,
        }

    def evaluate(self):
        try:
            params = RedirectInput.model_validate(self.inputs)
        except ValueError:
            return self.not_performed("The redirect is not configured correctly")
        destination = params.destination
        patient = resolve_patient(self.context)
        encounter = resolve_encounter(self.context)
        if patient is None:
            return self.not_performed("No patient to redirect for", destination)

        result = {
            "performed": True,
            "destination": destination,
            "patient": patient.external_id,
            "encounter": encounter.external_id if encounter else None,
            "facility": (
                encounter.facility.external_id
                if encounter and encounter.facility_id
                else None
            ),
            "questionnaire": None,
            "template": None,
            "page": None,
        }
        handler = getattr(self, f"resolve_{destination.value}")
        outcome = handler(params, patient, encounter)
        if isinstance(outcome, str):
            return self.not_performed(outcome, destination)
        result.update(outcome)
        return result

    def resolve_questionnaire(self, params, patient, encounter):
        from care.emr.models.questionnaire import Questionnaire
        from care.emr.resources.questionnaire.spec import (
            QuestionnaireStatus,
        )

        questionnaire = _get_by_external_id(Questionnaire, params.questionnaire)
        if questionnaire and questionnaire.latest_revision_id:
            questionnaire = questionnaire.latest_revision
        if (
            not questionnaire
            or questionnaire.status != QuestionnaireStatus.active.value
        ):
            return "The next questionnaire is no longer available"
        blocker = self.questionnaire_blocker(questionnaire, patient, encounter)
        if blocker:
            return blocker
        return {
            "questionnaire": {
                "id": str(questionnaire.external_id),
                "slug": questionnaire.slug,
                "title": questionnaire.title,
                "subject_type": questionnaire.subject_type,
            },
            "message": f"Opening “{questionnaire.title}”",
        }

    def questionnaire_blocker(self, questionnaire, patient, encounter):
        """Why the submitter cannot fill `questionnaire` for this patient or
        encounter, or None when they can."""
        from care.emr.resources.questionnaire.spec import SubjectType

        title = questionnaire.title
        if (
            encounter is not None
            and questionnaire.facility_id
            and questionnaire.facility_id != encounter.facility_id
        ):
            return f"\u201c{title}\u201d belongs to another facility"
        if not _can_read_questionnaire(self.user, questionnaire):
            return "You do not have access to the next questionnaire"
        if questionnaire.subject_type == SubjectType.encounter.value:
            if encounter is None:
                return f"\u201c{title}\u201d needs an encounter"
            allowed = AuthorizationController.call(
                "can_submit_encounter_questionnaire_obj", self.user, encounter
            )
        elif questionnaire.subject_type == SubjectType.patient.value:
            allowed = AuthorizationController.call(
                "can_submit_questionnaire_patient_obj", self.user, patient
            )
        else:
            return f"\u201c{title}\u201d cannot be opened from here"
        if not allowed:
            return f"You do not have permission to fill \u201c{title}\u201d"
        return None

    def resolve_report(self, params, patient, encounter):
        from care.emr.models.encounter import Encounter
        from care.emr.models.patient import Patient
        from care.emr.models.report.template import Template
        from care.emr.resources.report.template.spec import TemplateStatusOptions

        template = _get_by_external_id(Template, params.template)
        subject_model = _template_subject_model(template) if template else None
        # Account and other non-patient reports are refused when the
        # questionnaire is saved; one that changed since is just unavailable.
        if (
            not template
            or template.status != TemplateStatusOptions.active.value
            or subject_model not in (Encounter, Patient)
        ):
            return "The report template is no longer available"
        if subject_model is Encounter and encounter is None:
            return f"“{template.name}” needs an encounter"
        facility = encounter.facility if encounter else template.facility
        if facility is None:
            return f"“{template.name}” needs a facility to open in"
        if template.facility_id and template.facility_id != facility.id:
            return f"“{template.name}” belongs to another facility"
        if not AuthorizationController.call(
            "can_generate_report_from_template", self.user, facility
        ):
            return f"You do not have permission to view “{template.name}”"
        return {
            "template": {
                "id": str(template.external_id),
                "slug": template.slug,
                "name": template.name,
                "subject": "encounter" if subject_model is Encounter else "patient",
            },
            "facility": facility.external_id,
            "message": f"Opening “{template.name}”",
        }

    def resolve_patient(self, params, patient, encounter):
        page = params.patient_page or PatientPage.updates
        return {"page": page.value, "message": "Opening the patient"}

    def resolve_encounter(self, params, patient, encounter):
        if encounter is None:
            return "There is no encounter to open"
        page = params.encounter_page or EncounterPage.updates
        return {"page": page.value, "message": "Opening the encounter"}

    @classmethod
    def authorize(cls, request, user, params: dict) -> bool:
        from care.emr.models.questionnaire import Questionnaire
        from care.emr.models.report.template import Template
        from care.emr.resources.questionnaire.spec import (
            SubjectType,
        )

        try:
            parsed = RedirectInput.model_validate(params)
        except ValueError as e:
            raise ValidationError("Choose where the redirect should go") from e

        if parsed.destination == RedirectDestination.questionnaire:
            if not parsed.questionnaire:
                raise ValidationError("Choose the questionnaire to open")
            questionnaire = _get_by_external_id(Questionnaire, parsed.questionnaire)
            if not questionnaire:
                raise ValidationError("The chosen questionnaire does not exist")
            if not _can_read_questionnaire(user, questionnaire):
                raise ValidationError("You do not have access to that questionnaire")
            if questionnaire.subject_type not in (
                SubjectType.patient.value,
                SubjectType.encounter.value,
            ):
                err = f"Questionnaire “{questionnaire.title}” is not a patient or encounter questionnaire"
                raise ValidationError(err)
        elif parsed.destination == RedirectDestination.report:
            if not parsed.template:
                raise ValidationError("Choose the report template to open")
            template = _get_by_external_id(Template, parsed.template)
            if not template:
                raise ValidationError("The chosen report template does not exist")
            from care.emr.models.encounter import Encounter
            from care.emr.models.patient import Patient

            if _template_subject_model(template) not in (Encounter, Patient):
                err = f"Report template “{template.name}” is not a patient or encounter report"
                raise ValidationError(err)
        return True
