from types import SimpleNamespace
from uuid import uuid4

from model_bakery import baker
from rest_framework.exceptions import ValidationError

from care.action_evaluator.base import ActionEvaluator
from care.emr.models.questionnaire import Questionnaire
from care.emr.registries.actions.instruction import ActionInstructionRegistry
from care.utils.tests.base import CareAPITestBase

from questionnaire_actions.instructions.redirect import RedirectInstruction


class RedirectInstructionTests(CareAPITestBase):
    def setUp(self):
        super().setUp()
        self.user = self.create_super_user()
        self.facility = self.create_facility(user=self.user)
        self.organization = self.create_facility_organization(facility=self.facility)
        self.patient = self.create_patient()
        self.encounter = self.create_encounter(
            patient=self.patient,
            facility=self.facility,
            organization=self.organization,
        )
        # What the evaluator sees for an encounter questionnaire submit: the
        # response, which points at its patient and encounter.
        self.response = SimpleNamespace(patient=self.patient, encounter=self.encounter)

    def questionnaire(self, slug="follow-up", **kwargs):
        fields = {"title": "Follow-up", "subject_type": "encounter", "status": "active"}
        return Questionnaire.objects.create(slug=slug, **{**fields, **kwargs})

    def template(self, **kwargs):
        fields = {
            "facility": self.facility,
            "slug": "discharge-summary",
            "name": "Discharge summary",
            "status": "active",
            "context": "encounter_base",
        }
        return baker.make("emr.Template", **{**fields, **kwargs})

    def evaluate(self, params, context=None, user=None):
        return RedirectInstruction(
            None,
            user or self.user,
            self.response if context is None else context,
            params,
            {},
            {},
        ).evaluate()

    def authorize(self, params, user=None):
        return RedirectInstruction.authorize(None, user or self.user, params)

    # Registration and Studio

    def test_is_registered(self):
        self.assertIs(
            ActionInstructionRegistry.get_instruction("redirect"), RedirectInstruction
        )

    def test_schema_carries_the_studio_hints(self):
        rendered = RedirectInstruction.render_dict()
        self.assertEqual(rendered["instruction_type"], "REDIRECT")
        properties = rendered["input_schema"]["properties"]
        self.assertEqual(properties["questionnaire"]["x-care-picker"], "questionnaire")
        self.assertEqual(properties["template"]["x-care-picker"], "report_template")
        for field, destination in (
            ("questionnaire", "questionnaire"),
            ("template", "report"),
            ("patient_page", "patient"),
            ("encounter_page", "encounter"),
        ):
            with self.subTest(field=field):
                self.assertEqual(
                    properties[field]["x-care-show-when"], {"destination": destination}
                )

    # Questionnaire

    def test_opens_an_encounter_questionnaire(self):
        questionnaire = self.questionnaire()
        result = self.evaluate(
            {
                "destination": "questionnaire",
                "questionnaire": str(questionnaire.external_id),
            }
        )
        self.assertTrue(result["performed"])
        self.assertEqual(result["destination"].value, "questionnaire")
        self.assertEqual(result["patient"], self.patient.external_id)
        self.assertEqual(result["encounter"], self.encounter.external_id)
        self.assertEqual(result["facility"], self.facility.external_id)
        self.assertEqual(
            result["questionnaire"],
            {
                "id": str(questionnaire.external_id),
                "slug": "follow-up",
                "title": "Follow-up",
                "subject_type": "encounter",
            },
        )

    def test_follows_the_latest_revision(self):
        latest = self.questionnaire(slug="follow-up-v2", title="Follow-up v2")
        older = self.questionnaire(status="retired", latest_revision=latest)
        result = self.evaluate(
            {"destination": "questionnaire", "questionnaire": str(older.external_id)}
        )
        self.assertEqual(result["questionnaire"]["slug"], "follow-up-v2")

    def test_inactive_or_missing_questionnaire_is_not_opened(self):
        retired = self.questionnaire(status="retired")
        for questionnaire_id in (str(retired.external_id), str(uuid4())):
            with self.subTest(questionnaire=questionnaire_id):
                result = self.evaluate(
                    {"destination": "questionnaire", "questionnaire": questionnaire_id}
                )
                self.assertFalse(result["performed"])
                self.assertEqual(
                    result["message"], "The next questionnaire is no longer available"
                )

    def test_questionnaire_of_another_facility_is_not_opened(self):
        other = self.create_facility(user=self.user)
        questionnaire = self.questionnaire(facility=other)
        result = self.evaluate(
            {
                "destination": "questionnaire",
                "questionnaire": str(questionnaire.external_id),
            }
        )
        self.assertFalse(result["performed"])
        self.assertIn("belongs to another facility", result["message"])

    def test_encounter_questionnaire_needs_an_encounter(self):
        questionnaire = self.questionnaire()
        result = self.evaluate(
            {
                "destination": "questionnaire",
                "questionnaire": str(questionnaire.external_id),
            },
            context=SimpleNamespace(patient=self.patient, encounter=None),
        )
        self.assertFalse(result["performed"])
        self.assertIn("needs an encounter", result["message"])

    def test_patient_questionnaire_opens_without_an_encounter(self):
        questionnaire = self.questionnaire(subject_type="patient")
        result = self.evaluate(
            {
                "destination": "questionnaire",
                "questionnaire": str(questionnaire.external_id),
            },
            context=SimpleNamespace(patient=self.patient, encounter=None),
        )
        self.assertTrue(result["performed"])
        self.assertIsNone(result["encounter"])
        self.assertIsNone(result["facility"])

    def test_user_without_permission_is_not_sent(self):
        questionnaire = self.questionnaire()
        result = self.evaluate(
            {
                "destination": "questionnaire",
                "questionnaire": str(questionnaire.external_id),
            },
            user=self.create_user(),
        )
        self.assertFalse(result["performed"])
        self.assertIn("You do not have permission", result["message"])

    # Report

    def test_opens_an_encounter_report(self):
        template = self.template()
        result = self.evaluate(
            {"destination": "report", "template": str(template.external_id)}
        )
        self.assertTrue(result["performed"])
        self.assertEqual(result["facility"], self.facility.external_id)
        self.assertEqual(
            result["template"],
            {
                "id": str(template.external_id),
                "slug": "discharge-summary",
                "name": "Discharge summary",
                "subject": "encounter",
            },
        )

    def test_patient_report_uses_the_templates_facility_without_an_encounter(self):
        template = self.template(context="patient_base")
        result = self.evaluate(
            {"destination": "report", "template": str(template.external_id)},
            context=SimpleNamespace(patient=self.patient, encounter=None),
        )
        self.assertTrue(result["performed"])
        self.assertEqual(result["template"]["subject"], "patient")
        self.assertEqual(result["facility"], self.facility.external_id)

    def test_unusable_reports_are_not_opened(self):
        for template in (
            self.template(context="account_base"),
            self.template(slug="draft", status="draft"),
        ):
            with self.subTest(template=template.slug):
                result = self.evaluate(
                    {"destination": "report", "template": str(template.external_id)}
                )
                self.assertFalse(result["performed"])
                self.assertEqual(
                    result["message"], "The report template is no longer available"
                )

    def test_report_of_another_facility_is_not_opened(self):
        template = self.template(facility=self.create_facility(user=self.user))
        result = self.evaluate(
            {"destination": "report", "template": str(template.external_id)}
        )
        self.assertFalse(result["performed"])
        self.assertIn("belongs to another facility", result["message"])

    # Patient and encounter pages

    def test_patient_page_defaults_to_updates(self):
        result = self.evaluate({"destination": "patient"})
        self.assertTrue(result["performed"])
        self.assertEqual(result["page"], "updates")
        result = self.evaluate({"destination": "patient", "patient_page": "accounts"})
        self.assertEqual(result["page"], "accounts")

    def test_encounter_page(self):
        result = self.evaluate(
            {"destination": "encounter", "encounter_page": "medicines"}
        )
        self.assertTrue(result["performed"])
        self.assertEqual(result["page"], "medicines")
        self.assertEqual(result["encounter"], self.encounter.external_id)

    def test_encounter_page_needs_an_encounter(self):
        result = self.evaluate(
            {"destination": "encounter"},
            context=SimpleNamespace(patient=self.patient, encounter=None),
        )
        self.assertFalse(result["performed"])
        self.assertEqual(result["message"], "There is no encounter to open")

    def test_needs_a_patient_and_a_valid_configuration(self):
        result = self.evaluate(
            {"destination": "patient"},
            context=SimpleNamespace(patient=None, encounter=None),
        )
        self.assertEqual(result["message"], "No patient to redirect for")
        result = self.evaluate({"destination": "somewhere"})
        self.assertEqual(
            result,
            {
                "performed": False,
                "destination": None,
                "message": "The redirect is not configured correctly",
            },
        )

    # Saving the questionnaire

    def test_authorize_accepts_valid_destinations(self):
        questionnaire = self.questionnaire()
        template = self.template()
        for params in (
            {
                "destination": "questionnaire",
                "questionnaire": str(questionnaire.external_id),
            },
            {"destination": "report", "template": str(template.external_id)},
            {"destination": "patient", "patient_page": "files"},
            {"destination": "encounter"},
        ):
            with self.subTest(params=params):
                self.assertTrue(self.authorize(params))

    def test_authorize_refuses_incomplete_or_unusable_choices(self):
        location_form = self.questionnaire(slug="rounds", subject_type="location")
        account_report = self.template(context="account_base")
        for params, message in (
            ({}, "Choose where the redirect should go"),
            ({"destination": "questionnaire"}, "Choose the questionnaire to open"),
            (
                {"destination": "questionnaire", "questionnaire": str(uuid4())},
                "does not exist",
            ),
            (
                {
                    "destination": "questionnaire",
                    "questionnaire": str(location_form.external_id),
                },
                "is not a patient or encounter",
            ),
            ({"destination": "report"}, "Choose the report template to open"),
            ({"destination": "report", "template": str(uuid4())}, "does not exist"),
            (
                {"destination": "report", "template": str(account_report.external_id)},
                "is not a patient or encounter",
            ),
        ):
            with (
                self.subTest(params=params),
                self.assertRaisesRegex(ValidationError, message),
            ):
                self.authorize(params)

    def test_runs_through_the_action_evaluator(self):
        questionnaire = self.questionnaire()
        actions = [
            {
                "condition": "True",
                "instructions": [
                    {
                        "slug": "redirect",
                        "context": "self",
                        "params": {
                            "destination": "questionnaire",
                            "questionnaire": str(questionnaire.external_id),
                        },
                    }
                ],
            }
        ]
        ActionEvaluator.authorize(None, self.user, actions[0])
        [outcome] = ActionEvaluator(
            None, self.user, "EncounterQuestionnaire", self.response, actions
        ).evaluate()
        self.assertEqual(outcome["slug"], "redirect")
        self.assertEqual(outcome["instruction_type"], "REDIRECT")
        self.assertTrue(outcome["results"]["performed"])
        self.assertEqual(outcome["results"]["questionnaire"]["slug"], "follow-up")
