from types import SimpleNamespace
from uuid import uuid4

from rest_framework.exceptions import ValidationError

from care.action_evaluator.base import ActionEvaluator
from care.emr.models.questionnaire import Questionnaire
from care.emr.registries.actions.instruction import ActionInstructionRegistry
from care.security.permissions.questionnaire import QuestionnairePermissions

from questionnaire_actions.instructions.redirect_to_questionnaire import (
    RedirectToQuestionnaireInstruction,
)
from questionnaire_actions.tests.base import RedirectTestBase


class RedirectToQuestionnaireTests(RedirectTestBase):
    instruction = RedirectToQuestionnaireInstruction

    def questionnaire(self, slug="follow-up", **kwargs):
        fields = {"title": "Follow-up", "subject_type": "encounter", "status": "active"}
        return Questionnaire.objects.create(slug=slug, **{**fields, **kwargs})

    def choices(self, user=None):
        """The dropdown Studio's instruction list shows `user`."""
        self.client.force_authenticate(user or self.user)
        response = self.client.get("/api/v1/action_configuration/instructions/")
        self.assertEqual(response.status_code, 200)
        [rendered] = [
            instruction
            for instruction in response.data["instructions"]
            if instruction["slug"] == "redirect_to_questionnaire"
        ]
        return rendered["input_schema"]["properties"]["questionnaire"].get("enum")

    # Studio

    def test_is_registered(self):
        self.assertIs(
            ActionInstructionRegistry.get_instruction("redirect_to_questionnaire"),
            RedirectToQuestionnaireInstruction,
        )
        rendered = RedirectToQuestionnaireInstruction.render_dict()
        self.assertEqual(rendered["instruction_type"], "REDIRECT")
        self.assertEqual(rendered["context"], "Encounter")
        self.assertEqual(rendered["input_schema"]["required"], ["questionnaire"])

    def test_studio_gets_a_dropdown_of_current_questionnaires(self):
        self.questionnaire(slug="follow-up")
        self.questionnaire(slug="intake", subject_type="patient")
        self.questionnaire(slug="ward", auth_context="facility", facility=self.facility)
        # Not offered: inactive, not about a patient or encounter, personal,
        # and older revisions.
        self.questionnaire(slug="retired", status="retired")
        self.questionnaire(slug="rounds", subject_type="location")
        self.questionnaire(
            slug="mine",
            auth_context="user",
            facility=self.facility,
            created_by=self.user,
        )
        latest = self.questionnaire(slug="edited")
        self.questionnaire(slug="edited-old", latest_revision=latest)
        choices = self.choices()
        for slug in ("follow-up", "intake", "ward", "edited"):
            self.assertIn(slug, choices)
        for slug in ("retired", "rounds", "mine", "edited-old"):
            self.assertNotIn(slug, choices)
        self.assertEqual(choices, sorted(set(choices)))

    def test_studio_list_shows_new_questionnaires_without_a_restart(self):
        self.questionnaire(slug="first")
        self.assertNotIn("brand-new", self.choices())
        self.questionnaire(slug="brand-new")
        self.assertIn("brand-new", self.choices())

    def test_studio_lists_only_questionnaires_the_user_can_read(self):
        reader = self.create_user()
        role = self.create_role_with_permissions(
            [QuestionnairePermissions.can_read_questionnaire.name]
        )
        self.attach_role_facility_organization_user(self.organization, reader, role)
        self.questionnaire(
            slug="ours",
            auth_context="facility",
            facility=self.facility,
            internal_organization_cache=[self.organization.id],
        )
        other_facility = self.create_facility(user=self.user)
        other_organization = self.create_facility_organization(facility=other_facility)
        self.questionnaire(
            slug="theirs",
            auth_context="facility",
            facility=other_facility,
            internal_organization_cache=[other_organization.id],
        )
        self.assertEqual(self.choices(reader), ["ours"])
        # The list CARE caches for everyone has no choices in it.
        self.assertIn("theirs", self.choices())
        self.assertEqual(self.choices(reader), ["ours"])

    def test_without_readable_questionnaires_it_stays_a_text_field(self):
        self.questionnaire(slug="hidden")
        self.assertIsNone(self.choices(self.create_user()))

    def test_is_registered_without_choices_in_the_shared_list(self):
        rendered = RedirectToQuestionnaireInstruction.render_dict()
        self.assertNotIn(
            "enum", rendered["input_schema"]["properties"]["questionnaire"]
        )

    # Submit

    def test_opens_an_encounter_questionnaire_by_slug(self):
        questionnaire = self.questionnaire()
        result = self.evaluate({"questionnaire": "follow-up"})
        self.assertEqual(
            result,
            {
                "performed": True,
                "patient": self.patient.external_id,
                "encounter": self.encounter.external_id,
                "facility": self.facility.external_id,
                "questionnaire": {
                    "id": str(questionnaire.external_id),
                    "slug": "follow-up",
                    "title": "Follow-up",
                    "subject_type": "encounter",
                },
            },
        )

    def test_a_questionnaire_id_works_too_and_follows_the_latest_revision(self):
        latest = self.questionnaire(slug="follow-up-v2", title="Follow-up v2")
        older = self.questionnaire(status="retired", latest_revision=latest)
        result = self.evaluate({"questionnaire": str(older.external_id)})
        self.assertEqual(result["questionnaire"]["slug"], "follow-up-v2")

    def test_the_encounters_facility_wins_over_the_instance(self):
        self.questionnaire(title="Instance")
        self.questionnaire(
            title="Other facility",
            auth_context="facility",
            facility=self.create_facility(user=self.user),
        )
        self.questionnaire(
            title="This facility", auth_context="facility", facility=self.facility
        )
        result = self.evaluate({"questionnaire": "follow-up"})
        self.assertEqual(result["questionnaire"]["title"], "This facility")

    def test_inactive_or_missing_questionnaire_is_not_opened(self):
        self.questionnaire(status="retired")
        for value in ("follow-up", "unknown", str(uuid4())):
            with self.subTest(value=value):
                self.assertEqual(
                    self.evaluate({"questionnaire": value}),
                    {
                        "performed": False,
                        "message": "The next questionnaire is no longer available",
                    },
                )

    def test_questionnaire_of_another_facility_is_not_opened(self):
        questionnaire = self.questionnaire(
            facility=self.create_facility(user=self.user)
        )
        result = self.evaluate({"questionnaire": str(questionnaire.external_id)})
        self.assertFalse(result["performed"])
        self.assertIn("belongs to another facility", result["message"])

    def test_encounter_questionnaire_needs_an_encounter(self):
        self.questionnaire()
        result = self.evaluate(
            {"questionnaire": "follow-up"}, context=self.no_encounter
        )
        self.assertFalse(result["performed"])
        self.assertIn("needs an encounter", result["message"])

    def test_patient_questionnaire_opens_without_an_encounter(self):
        self.questionnaire(subject_type="patient")
        result = self.evaluate(
            {"questionnaire": "follow-up"}, context=self.no_encounter
        )
        self.assertTrue(result["performed"])
        self.assertIsNone(result["encounter"])
        self.assertIsNone(result["facility"])

    def test_user_without_permission_is_not_sent(self):
        self.questionnaire()
        result = self.evaluate({"questionnaire": "follow-up"}, user=self.create_user())
        self.assertFalse(result["performed"])
        self.assertIn("You do not have permission", result["message"])

    def test_needs_a_patient_and_a_valid_configuration(self):
        self.questionnaire()
        result = self.evaluate(
            {"questionnaire": "follow-up"},
            context=SimpleNamespace(patient=None, encounter=None),
        )
        self.assertEqual(result["message"], "No patient to redirect for")
        self.assertEqual(
            self.evaluate({}),
            {"performed": False, "message": "The redirect is not configured correctly"},
        )

    # Saving the questionnaire

    def test_authorize(self):
        questionnaire = self.questionnaire()
        self.questionnaire(slug="rounds", subject_type="location")
        for value in (
            "follow-up",
            str(questionnaire.external_id),
            "{{ q_next_form }}",
        ):
            with self.subTest(value=value):
                self.assertTrue(self.authorize({"questionnaire": value}))
        for params, message in (
            ({}, "Choose the questionnaire to open"),
            ({"questionnaire": " "}, "Choose the questionnaire to open"),
            ({"questionnaire": "unknown"}, "There is no questionnaire"),
            ({"questionnaire": str(uuid4())}, "There is no questionnaire"),
            ({"questionnaire": "rounds"}, "There is no questionnaire"),
        ):
            with (
                self.subTest(params=params),
                self.assertRaisesRegex(ValidationError, message),
            ):
                self.authorize(params)

    def test_runs_through_the_action_evaluator(self):
        self.questionnaire()
        actions = [
            {
                "condition": "True",
                "instructions": [
                    {
                        "slug": "redirect_to_questionnaire",
                        "context": "self",
                        "params": {"questionnaire": "follow-up"},
                    }
                ],
            }
        ]
        ActionEvaluator.authorize(None, self.user, actions[0])
        for context_type, context in (
            ("EncounterQuestionnaire", self.response),
            ("Encounter", self.encounter),
        ):
            with self.subTest(context=context_type):
                [outcome] = ActionEvaluator(
                    None, self.user, context_type, context, actions
                ).evaluate()
                self.assertEqual(outcome["instruction_type"], "REDIRECT")
                self.assertTrue(outcome["results"]["performed"])
                self.assertEqual(
                    outcome["results"]["questionnaire"]["slug"], "follow-up"
                )
