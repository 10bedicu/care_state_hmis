from types import SimpleNamespace

from model_bakery import baker
from rest_framework.exceptions import ValidationError

from care.action_evaluator.base import ActionEvaluator
from care.emr.registries.actions.instruction import ActionInstructionRegistry

from questionnaire_actions.instructions.redirect_to_path import (
    RedirectToPathInstruction,
)
from questionnaire_actions.tests.base import RedirectTestBase


class RedirectToPathTests(RedirectTestBase):
    instruction = RedirectToPathInstruction

    def test_is_registered_with_a_plain_text_path(self):
        self.assertIs(
            ActionInstructionRegistry.get_instruction("redirect_to_path"),
            RedirectToPathInstruction,
        )
        rendered = RedirectToPathInstruction.render_dict()
        self.assertEqual(rendered["instruction_type"], "REDIRECT")
        self.assertEqual(rendered["context"], "Encounter")
        schema = rendered["input_schema"]
        self.assertEqual(schema["required"], ["path"])
        self.assertEqual(schema["properties"]["path"]["type"], "string")
        self.assertNotIn("x-care-picker", schema["properties"]["path"])

    def test_fills_in_the_encounters_ids(self):
        result = self.evaluate(
            {
                "path": "/facility/:facilityId/patient/:patientId/encounter/:encounterId/updates?x=:patientId",
            }
        )
        self.assertEqual(
            result,
            {
                "performed": True,
                "path": f"/facility/{self.facility.external_id}/patient/{self.patient.external_id}"
                f"/encounter/{self.encounter.external_id}/updates?x={self.patient.external_id}",
            },
        )

    def test_path_without_placeholders_is_opened_as_is(self):
        result = self.evaluate({"path": " /patients?x=a:patientId "})
        self.assertEqual(result["path"], "/patients?x=a:patientId")

    def test_needs_the_ids_it_names(self):
        result = self.evaluate(
            {"path": "/facility/:facilityId/patient/:patientId"},
            context=self.no_encounter,
        )
        self.assertFalse(result["performed"])
        self.assertIn("no encounter to fill in", result["message"])
        result = self.evaluate(
            {"path": "/patient/:patientId/questionnaire"}, context=self.no_encounter
        )
        self.assertEqual(
            result["path"], f"/patient/{self.patient.external_id}/questionnaire"
        )

    def test_must_be_a_care_path(self):
        for path, message in (
            ("", "Enter the path to open"),
            ("https://example.org", "Web addresses are not allowed"),
            ("HTTP://example.org", "Web addresses are not allowed"),
            ("facility/:facilityId", "single /"),
            ("//evil.example", "single /"),
            ("javascript:alert(1)", "single /"),
            ("/a b", "spaces or backslashes"),
            ("/a\\b", "spaces or backslashes"),
            ("/facility/{facility_id}", "without { }"),
            ("/billing/account/:account", "Unknown placeholder :account"),
        ):
            with self.subTest(path=path):
                with self.assertRaisesRegex(ValidationError, message):
                    self.authorize({"path": path})
                result = self.evaluate({"path": path})
                self.assertFalse(result["performed"])
                self.assertIn(message, result["message"])

    def account(self, **kwargs):
        fields = {
            "facility": self.facility,
            "patient": self.patient,
            "status": "active",
            "billing_status": "open",
            "name": "Account",
        }
        return baker.make("emr.Account", **{**fields, **kwargs})

    def test_fills_in_the_patients_open_account(self):
        self.account(name="Older")
        newest = self.account(name="Newest")
        # Not used: closed, inactive, another patient's, another facility's.
        self.account(billing_status="closed_baddebt")
        self.account(status="inactive")
        self.account(patient=self.create_patient())
        self.account(facility=self.create_facility(user=self.user))
        result = self.evaluate(
            {"path": "/facility/:facilityId/billing/account/:accountId"}
        )
        self.assertEqual(
            result["path"],
            f"/facility/{self.facility.external_id}/billing/account/{newest.external_id}",
        )

    def test_account_path_needs_an_open_account_and_an_encounter(self):
        self.account(billing_status="closed_baddebt")
        path = {"path": "/facility/:facilityId/billing/account/:accountId"}
        self.assertEqual(
            self.evaluate(path),
            {
                "performed": False,
                "message": "The page was not opened: the patient has no open account in this facility",
            },
        )
        result = self.evaluate(
            {"path": "/patient/:patientId/account/:accountId"},
            context=self.no_encounter,
        )
        self.assertIn("no encounter to fill in", result["message"])

    def test_path_from_an_answer_is_checked_on_submit(self):
        self.assertTrue(self.authorize({"path": '{{ f"/patients?search={q_name}" }}'}))
        self.assertTrue(
            self.authorize(
                {"path": "/facility/:facilityId/patient/:patientId/accounts"}
            )
        )

    def test_needs_a_patient_and_a_valid_configuration(self):
        result = self.evaluate(
            {"path": "/patients"},
            context=SimpleNamespace(patient=None, encounter=None),
        )
        self.assertEqual(result["message"], "No patient to redirect for")
        self.assertEqual(
            self.evaluate({}),
            {"performed": False, "message": "The redirect is not configured correctly"},
        )
        with self.assertRaisesRegex(ValidationError, "Enter the path to open"):
            self.authorize({})

    def test_runs_through_the_action_evaluator(self):
        actions = [
            {
                "condition": "True",
                "instructions": [
                    {
                        "slug": "redirect_to_path",
                        "context": "self",
                        "params": {
                            "path": "/facility/:facilityId/patient/:patientId/accounts"
                        },
                    }
                ],
            }
        ]
        ActionEvaluator.authorize(None, self.user, actions[0])
        expected = f"/facility/{self.facility.external_id}/patient/{self.patient.external_id}/accounts"
        for context_type, context in (
            ("EncounterQuestionnaire", self.response),
            ("Encounter", self.encounter),
        ):
            with self.subTest(context=context_type):
                [outcome] = ActionEvaluator(
                    None, self.user, context_type, context, actions
                ).evaluate()
                self.assertEqual(outcome["instruction_type"], "REDIRECT")
                self.assertEqual(outcome["results"]["path"], expected)
