from types import SimpleNamespace

from care.utils.tests.base import CareAPITestBase


class RedirectTestBase(CareAPITestBase):
    instruction = None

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
        self.no_encounter = SimpleNamespace(patient=self.patient, encounter=None)

    def evaluate(self, params, context=None, user=None):
        return self.instruction(
            None,
            user or self.user,
            self.response if context is None else context,
            params,
            {},
            {},
        ).evaluate()

    def authorize(self, params, user=None):
        return self.instruction.authorize(None, user or self.user, params)
