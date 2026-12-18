import uuid
from unittest.mock import patch

from django.core.cache.backends.locmem import LocMemCache
from django.urls import reverse

from care.action_evaluator.base import ActionEvaluator
from care.emr.api.viewsets.encounter import EncounterViewSet
from care.emr.models.action import Action
from care.utils.tests.base import CareAPITestBase


class EncounterResultsTests(CareAPITestBase):
    """Creating an encounter returns what its "Encounters" configurations reported."""

    def setUp(self):
        super().setUp()
        # Configurations are cached per context and facility; keep tests apart.
        action_cache = patch(
            "care.emr.models.action.cache", LocMemCache(str(uuid.uuid4()), {})
        )
        action_cache.start()
        self.addCleanup(action_cache.stop)
        self.user = self.create_super_user()
        self.client.force_authenticate(self.user)
        self.facility = self.create_facility(user=self.user)
        self.organization = self.create_facility_organization(facility=self.facility)
        self.patient = self.create_patient()

    def add_configuration(self, instructions, facility=None):
        return Action.objects.create(
            name="After an encounter is created",
            action_context="ENCOUNTER",
            facility=facility,
            actions=[{"condition": "True", "instructions": instructions}],
        )

    def create(self):
        response = self.client.post(
            reverse("encounter-list"),
            {
                "patient": str(self.patient.external_id),
                "facility": str(self.facility.external_id),
                "status": "in_progress",
                "encounter_class": "imp",
                "priority": "elective",
                "organizations": [str(self.organization.external_id)],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def test_is_installed(self):
        self.assertEqual(
            EncounterViewSet.perform_actions.__name__, "perform_actions_keeping_results"
        )
        self.assertEqual(
            EncounterViewSet.handle_create.__name__, "handle_create_returning_results"
        )

    def test_create_returns_the_redirect(self):
        self.add_configuration(
            [
                {
                    "slug": "redirect_to_path",
                    "context": "self",
                    "params": {
                        "path": "/facility/:facilityId/patient/:patientId/accounts"
                    },
                }
            ]
        )
        data = self.create()
        [[outcome]] = data["_actions"]
        self.assertEqual(outcome["slug"], "redirect_to_path")
        self.assertEqual(outcome["instruction_type"], "REDIRECT")
        self.assertTrue(outcome["results"]["performed"])
        self.assertEqual(
            outcome["results"]["path"],
            f"/facility/{self.facility.external_id}/patient/{self.patient.external_id}/accounts",
        )

    def test_runs_configurations_once(self):
        self.add_configuration(
            [{"slug": "logging", "context": "self", "params": {"message": "created"}}]
        )
        with patch.object(
            ActionEvaluator, "evaluate", autospec=True, side_effect=lambda evaluator: []
        ) as evaluate:
            data = self.create()
        self.assertEqual(evaluate.call_count, 1)
        self.assertEqual(data["_actions"], [[]])

    def test_create_without_configurations_returns_no_results(self):
        self.assertEqual(self.create()["_actions"], [])

    def test_reads_and_updates_are_untouched(self):
        self.add_configuration(
            [{"slug": "logging", "context": "self", "params": {"message": "created"}}]
        )
        data = self.create()
        detail = reverse("encounter-detail", kwargs={"external_id": data["id"]})
        self.assertNotIn("_actions", self.client.get(detail).data)
