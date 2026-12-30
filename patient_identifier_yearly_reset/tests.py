from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.urls import reverse
from freezegun import freeze_time

from care.emr.locks.billing import PatientCreateLock
from care.emr.models.patient import PatientIdentifier, PatientIdentifierConfig
from care.emr.resources.patient_identifier.default_expression_evaluator import (
    evaluate_patient_facility_default_values,
    evaluate_patient_instance_default_values,
)
from care.utils.tests.base import CareAPITestBase

UHID_FORMAT = "f'{current_year_yyyy}{patient_count:07d}'"
STARTING_NUMBER_FORMAT = "f'20{current_year_yy}{15000 + patient_count:07d}'"
NEW_FORMAT = "f'20{current_year_yy}{patient_count:07d}'"


def ist(*args):
    return freeze_time(datetime(*args, tzinfo=ZoneInfo("Asia/Kolkata")))


class PatientIdentifierYearlyResetTests(CareAPITestBase):
    def setUp(self):
        self.client.force_authenticate(user=self.create_super_user())
        self.geo_organization = self.create_organization(org_type="govt")
        self.uhid = self.create_config(UHID_FORMAT)

    def create_config(self, default_value, facility=None):
        return PatientIdentifierConfig.objects.create(
            status="active",
            facility=facility,
            config={
                "use": "official",
                "system": f"test-{uuid4()}",
                "required": False,
                "unique": True,
                "regex": "",
                "display": "UHID",
                "default_value": default_value,
            },
        )

    def register(self, config=None, **data):
        PatientCreateLock().release()
        response = self.client.post(
            reverse("patient-list"),
            {
                "name": "Test Patient",
                "gender": "female",
                "phone_number": "+919876543210",
                "blood_group": "unknown",
                "date_of_birth": "1990-01-01",
                "geo_organization": str(self.geo_organization.external_id),
                **data,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        config = config or self.uhid
        return next(
            identifier["value"] for identifier in response.data["instance_identifiers"] if identifier["config"]["id"] == str(config.external_id)
        )

    def change_format(self, config, uhid_format):
        response = self.client.put(
            reverse("patient-identifier-config-detail", kwargs={"external_id": config.external_id}),
            {"config": {**config.config, "default_value": uhid_format}, "status": "active", "facility": None},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn("uhid_counter", str(response.data))

    def test_count_restarts_every_year_at_midnight_ist(self):
        with ist(2026, 12, 31, 23, 59):
            self.assertEqual(self.register(), "20260000000")
            self.assertEqual(self.register(), "20260000001")
        with ist(2027, 1, 1, 0, 1):
            self.assertEqual(self.register(), "20270000001")
        with ist(2027, 12, 31, 23, 59):
            self.assertEqual(self.register(), "20270000002")
        with ist(2028, 1, 1, 0, 1):
            self.assertEqual(self.register(), "20280000001")

    def test_other_formats_with_a_year(self):
        formats = {
            "two-digit year": ("f'{current_year_yy}{patient_count:07d}'", "260000000", "270000001"),
            "starting number": (STARTING_NUMBER_FORMAT, "20260015000", "20270015001"),
        }
        for name, (uhid_format, last_year, this_year) in formats.items():
            with self.subTest(name):
                config = self.create_config(uhid_format)
                with ist(2026, 12, 31, 12, 0):
                    self.assertEqual(self.register(config), last_year)
                with ist(2027, 1, 1, 0, 1):
                    self.assertEqual(self.register(config), this_year)

    def test_starting_number_removed_before_first_patient_of_the_year(self):
        config = self.create_config(STARTING_NUMBER_FORMAT)
        with ist(2026, 12, 31, 23, 59):
            self.assertEqual(self.register(config), "20260015000")
        with ist(2027, 1, 1, 0, 1):
            self.change_format(config, NEW_FORMAT)
            self.assertEqual(self.register(config), "20270000001")

    def test_starting_number_removed_after_first_patient_of_the_year(self):
        config = self.create_config(STARTING_NUMBER_FORMAT)
        with ist(2027, 1, 1, 0, 1):
            self.assertEqual(self.register(config), "20270015001")
            self.change_format(config, NEW_FORMAT)
            self.assertEqual(self.register(config), "20270000002")

    def test_config_saved_while_a_patient_is_registered(self):
        with ist(2027, 1, 1, 0, 1):
            self.register()
            config = PatientIdentifierConfig.objects.get(id=self.uhid.id)
            self.assertEqual(self.register(), "20270000002")
            config.save()
            self.assertEqual(self.register(), "20270000003")

    def test_number_grows_past_seven_digits(self):
        self.uhid.meta = {"uhid_counter": {"year": 2027, "last_number": 9_999_998}}
        self.uhid.save()
        with ist(2027, 12, 1):
            self.assertEqual(self.register(), "20279999999")
            self.assertEqual(self.register(), "202710000000")
            self.assertEqual(self.register(), "202710000001")

    def test_number_typed_by_staff_is_kept_and_skipped(self):
        identifiers = [{"config": str(self.uhid.external_id), "value": "20270000001"}]
        with ist(2027, 1, 1, 12, 0):
            self.assertEqual(self.register(identifiers=identifiers), "20270000001")
            self.assertEqual(self.register(), "20270000002")

    def test_deleted_uhid_is_not_reused(self):
        with ist(2027, 1, 1, 12, 0):
            self.assertEqual(self.register(), "20270000001")
            PatientIdentifier.objects.get(config=self.uhid).delete()
            self.assertEqual(self.register(), "20270000002")

    def test_format_without_year_is_not_reset(self):
        test_number = self.create_config("f'{patient_count:04d}'")
        with ist(2026, 12, 31, 12, 0):
            self.assertEqual(self.register(test_number), "0000")
        with ist(2027, 1, 1, 12, 0):
            self.assertEqual(self.register(test_number), "0001")

    def test_patient_created_outside_the_api(self):
        patient = self.create_patient()
        with ist(2027, 1, 1, 12, 0):
            evaluate_patient_instance_default_values(patient)
        self.assertEqual(PatientIdentifier.objects.get(patient=patient, config=self.uhid).value, "20270000001")

    def test_facilities_count_separately(self):
        user = self.create_user()
        values = []
        with ist(2027, 1, 1, 12, 0):
            for _ in range(2):
                facility = self.create_facility(user=user)
                config = self.create_config(UHID_FORMAT, facility=facility)
                patient = self.create_patient()
                evaluate_patient_facility_default_values(patient, facility)
                values.append(PatientIdentifier.objects.get(patient=patient, config=config).value)
        self.assertEqual(values, ["20270000001", "20270000001"])
