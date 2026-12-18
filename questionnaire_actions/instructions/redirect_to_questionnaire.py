import uuid

from django.db.models import Case, IntegerField, Q, When
from pydantic import UUID4, BaseModel, Field
from rest_framework.exceptions import ValidationError

from care.action_evaluator.context_engine.contexts.core import EncounterContext
from care.action_evaluator.instruction_engine.base import (
    BaseInstruction,
    InstructionType,
)
from care.security.authorization.base import AuthorizationController

from questionnaire_actions.instructions.common import (
    is_expression,
    not_performed,
    redirect_subject,
)


class RedirectToQuestionnaireInput(BaseModel):
    # Studio shows a dropdown for a string with an `enum`. The choices depend
    # on who is asking, so `studio.py` adds them to each response of the
    # instruction list. A questionnaire id is accepted too.
    questionnaire: str = Field(
        title="Questionnaire",
        description="Opened for the same patient, and encounter when there is one.",
    )


class RedirectToQuestionnaireOutput(BaseModel):
    performed: bool
    patient: UUID4 | None = None
    encounter: UUID4 | None = None
    facility: UUID4 | None = None
    questionnaire: dict | None = None
    # Set only when the questionnaire is not opened: CARE shows any result
    # that has a message as a toast.
    message: str | None = None


def _as_uuid(value: str):
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def current_questionnaires():
    """Current revisions of patient and encounter questionnaires. An edited
    questionnaire keeps its id on the head row; older revisions point to it
    through `latest_revision`."""
    from care.emr.models.questionnaire import Questionnaire
    from care.emr.resources.questionnaire.spec import SubjectType

    return Questionnaire.objects.filter(
        deleted=False,
        latest_revision__isnull=True,
        subject_type__in=[SubjectType.patient.value, SubjectType.encounter.value],
    )


def questionnaire_choices(user) -> list[str]:
    """Slugs of the active questionnaires Studio offers `user`, sorted.

    Only those `user` can read, by the rule CARE's own questionnaire list
    uses. Personal questionnaires are left out: other people could not fill
    them. A slug used in several scopes is listed once; on submit, the one
    the encounter's facility can use is opened.
    """
    from care.emr.resources.questionnaire.spec import (
        QuestionnaireAuthContext,
        QuestionnaireStatus,
    )

    readable = AuthorizationController.call(
        "get_filtered_questionnaires",
        current_questionnaires().filter(status=QuestionnaireStatus.active.value),
        user,
    )
    return sorted(
        set(
            readable.exclude(
                auth_context=QuestionnaireAuthContext.user.value
            ).values_list("slug", flat=True)
        )
    )


def find_questionnaire(value: str, facility, user):
    """The questionnaire a stored value names: by id, followed to its latest
    revision, or by slug. Slugs are unique per scope, not globally, so the
    most specific one usable in `facility` wins: the submitter's own, the
    facility's, its organizations', then the instance's."""
    from care.emr.models.questionnaire import Questionnaire
    from care.emr.resources.questionnaire.spec import QuestionnaireAuthContext

    if questionnaire_id := _as_uuid(value):
        questionnaire = Questionnaire.objects.filter(
            external_id=questionnaire_id
        ).first()
        if questionnaire and questionnaire.latest_revision_id:
            questionnaire = questionnaire.latest_revision
        return questionnaire

    auth = QuestionnaireAuthContext
    return (
        current_questionnaires()
        .filter(slug=value)
        .filter(
            Q(auth_context=auth.user.value, created_by=user)
            | Q(auth_context=auth.facility.value, facility=facility)
            | Q(
                auth_context=auth.facility_organization.value,
                facility_organization__facility=facility,
            )
            | Q(auth_context=auth.instance.value)
        )
        .annotate(
            scope_rank=Case(
                When(auth_context=auth.user.value, then=0),
                When(auth_context=auth.facility.value, then=1),
                When(auth_context=auth.facility_organization.value, then=2),
                default=3,
                output_field=IntegerField(),
            )
        )
        .order_by("scope_rank", "-modified_date")
        .first()
    )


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


class RedirectToQuestionnaireInstruction(BaseInstruction):
    """Open another questionnaire for the same patient, and encounter when
    there is one, once the form is saved. The backend only resolves and
    checks the questionnaire; the frontend owns the route it maps to."""

    slug = "redirect_to_questionnaire"
    # Acts on the encounter, so Studio offers it on encounter questionnaires
    # (through the response's encounter) and the Actions page offers it for
    # "Encounters" configurations.
    context = EncounterContext
    instruction_type = InstructionType.REDIRECT
    input_schema = RedirectToQuestionnaireInput
    output_schema = RedirectToQuestionnaireOutput

    def evaluate(self):
        from care.emr.resources.questionnaire.spec import QuestionnaireStatus

        try:
            params = RedirectToQuestionnaireInput.model_validate(self.inputs)
        except ValueError:
            return not_performed("The redirect is not configured correctly")
        patient, encounter = redirect_subject(self.context)
        if patient is None:
            return not_performed("No patient to redirect for")

        questionnaire = find_questionnaire(
            params.questionnaire.strip(),
            encounter.facility if encounter else None,
            self.user,
        )
        if (
            not questionnaire
            or questionnaire.status != QuestionnaireStatus.active.value
        ):
            return not_performed("The next questionnaire is no longer available")
        if blocker := self.questionnaire_blocker(questionnaire, patient, encounter):
            return not_performed(blocker)
        return {
            "performed": True,
            "patient": patient.external_id,
            "encounter": encounter.external_id if encounter else None,
            "facility": (
                encounter.facility.external_id
                if encounter and encounter.facility_id
                else None
            ),
            "questionnaire": {
                "id": str(questionnaire.external_id),
                "slug": questionnaire.slug,
                "title": questionnaire.title,
                "subject_type": questionnaire.subject_type,
            },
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

    @classmethod
    def authorize(cls, request, user, params: dict) -> bool:
        from care.emr.models.questionnaire import Questionnaire
        from care.emr.resources.questionnaire.spec import SubjectType

        try:
            parsed = RedirectToQuestionnaireInput.model_validate(params)
        except ValueError as e:
            raise ValidationError("Choose the questionnaire to open") from e
        value = parsed.questionnaire.strip()
        if not value:
            raise ValidationError("Choose the questionnaire to open")
        # An answer inserted with Studio's (x) button is only known at submit
        # time, and checked then.
        if is_expression(value):
            return True
        if questionnaire_id := _as_uuid(value):
            candidates = list(
                Questionnaire.objects.filter(external_id=questionnaire_id)
            )
        else:
            candidates = list(current_questionnaires().filter(slug=value))
        if not candidates:
            raise ValidationError(f"There is no questionnaire \u201c{value}\u201d")
        readable = [q for q in candidates if _can_read_questionnaire(user, q)]
        if not readable:
            raise ValidationError("You do not have access to that questionnaire")
        if not any(
            q.subject_type in (SubjectType.patient.value, SubjectType.encounter.value)
            for q in readable
        ):
            err = f"Questionnaire \u201c{readable[0].title}\u201d is not a patient or encounter questionnaire"
            raise ValidationError(err)
        return True
