from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from celery import current_app
from celery.schedules import crontab
from django.urls import reverse
from freezegun import freeze_time

from care.emr.locks.billing import PatientCreateLock
from care.emr.models.patient import PatientIdentifier, PatientIdentifierConfig
from care.emr.resources.patient_identifier.default_expression_evaluator import evaluate_patient_facility_default_values
from care.utils.tests.base import CareAPITestBase
from patient_identifier_yearly_reset.tasks import restart_uhid_count

UHID_FORMAT = "f'{current_year_yyyy}{patient_count:07d}'"


def ist(*args):
    return freeze_time(datetime(*args, tzinfo=ZoneInfo("Asia/Kolkata")))


class PatientIdentifierYearlyResetTests(CareAPITestBase):
    def setUp(self):
        self.client.force_authenticate(user=self.create_super_user())
        self.geo_organization = self.create_organization(org_type="govt")
        self.uhid = self.create_config(UHID_FORMAT)

    def create_config(self, default_value, facility=None, display="UHID"):
        return PatientIdentifierConfig.objects.create(
            status="active",
            facility=facility,
            config={
                "use": "official",
                "system": f"test-{uuid4()}",
                "required": False,
                "unique": True,
                "regex": "",
                "display": display,
                "default_value": default_value,
            },
        )

    def register(self, config=None):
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
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        config = config or self.uhid
        return next(
            identifier["value"] for identifier in response.data["instance_identifiers"] if identifier["config"]["id"] == str(config.external_id)
        )

    def test_count_restarts_every_year_at_midnight_ist(self):
        with ist(2026, 12, 31, 23, 59):
            self.assertEqual(self.register(), "20260000000")
            self.assertEqual(self.register(), "20260000001")
        with ist(2027, 1, 1, 0, 0):
            restart_uhid_count()
            self.assertEqual(self.register(), "20270000001")
        with ist(2027, 12, 31, 23, 59):
            self.assertEqual(self.register(), "20270000002")
        with ist(2028, 1, 1, 0, 0):
            restart_uhid_count()
            self.assertEqual(self.register(), "20280000001")

    def test_other_formats(self):
        formats = {
            "two-digit year": ("f'{current_year_yy}{patient_count:07d}'", "260000000", "270000001", "280000001"),
            "starting number": ("f'20{current_year_yy}{15000 + patient_count:07d}'", "20260015000", "20270000001", "20280000001"),
        }
        for name, (uhid_format, *expected) in formats.items():
            with self.subTest(name):
                config = self.create_config(uhid_format)
                with ist(2026, 12, 31, 12, 0):
                    values = [self.register(config)]
                for year in (2027, 2028):
                    with ist(year, 1, 1, 0, 0):
                        restart_uhid_count()
                        values.append(self.register(config))
                self.assertEqual(values, expected)

    def test_second_run_does_not_restart_again(self):
        with ist(2027, 1, 1, 0, 0):
            restart_uhid_count()
            restart_uhid_count()
            self.assertEqual(self.register(), "20270000001")
            restart_uhid_count()
            self.assertEqual(self.register(), "20270000002")

    def test_run_before_the_new_year_changes_nothing(self):
        with ist(2026, 12, 31, 23, 59):
            self.register()
            restart_uhid_count()
            self.assertEqual(self.register(), "20260000001")

    def test_late_run_does_not_restart(self):
        with ist(2026, 12, 31, 12, 0):
            self.register()
        with ist(2027, 1, 1, 6, 0):
            self.assertEqual(self.register(), "20270000001")
            restart_uhid_count()
            self.assertEqual(self.register(), "20270000002")

    def test_late_run_in_a_later_year_still_restarts(self):
        with ist(2027, 1, 1, 0, 0):
            restart_uhid_count()
        with ist(2028, 1, 5, 12, 0):
            self.assertEqual(self.register(), "20270000001")
            restart_uhid_count()
            self.assertEqual(self.register(), "20280000001")

    def test_old_uhid_starting_with_the_new_year_does_not_stop_the_restart(self):
        config = self.create_config("f'{current_year_yy}{patient_count:07d}'")
        PatientIdentifier.objects.create(patient=self.create_patient(), config=config, value="27123")
        with ist(2027, 1, 1, 0, 0):
            restart_uhid_count()
            self.assertEqual(self.register(config), "270000001")

    def test_job_is_scheduled_for_midnight_on_1_january(self):
        schedule = current_app.conf.beat_schedule["restart_uhid_count_every_year"]
        self.assertEqual(schedule["task"], restart_uhid_count.name)
        self.assertEqual(schedule["schedule"], crontab(minute=0, hour=0, day_of_month=1, month_of_year=1))

    def test_other_identifiers_are_not_changed(self):
        test_number = self.create_config("f'{patient_count:04d}'", display="Test Number")
        typed_uhid = self.create_config(None)
        with ist(2027, 1, 1, 0, 0):
            restart_uhid_count()
        for config, default_value in ((test_number, "f'{patient_count:04d}'"), (typed_uhid, None)):
            config.refresh_from_db()
            self.assertEqual(config.config["default_value"], default_value)

    def test_new_format_can_be_saved_from_the_config_screen(self):
        with ist(2027, 1, 1, 0, 0):
            restart_uhid_count()
            self.uhid.refresh_from_db()
            response = self.client.put(
                reverse("patient-identifier-config-detail", kwargs={"external_id": self.uhid.external_id}),
                {"config": self.uhid.config, "status": "active", "facility": None},
                format="json",
            )
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(self.register(), "20270000001")

    def test_facilities_count_separately(self):
        user = self.create_user()
        facilities = [self.create_facility(user=user) for _ in range(2)]
        configs = [self.create_config(UHID_FORMAT, facility=facility) for facility in facilities]
        with ist(2026, 12, 31, 12, 0):
            evaluate_patient_facility_default_values(self.create_patient(), facilities[0])
        with ist(2027, 1, 1, 0, 0):
            restart_uhid_count()
            patient = self.create_patient()
            for facility, config in zip(facilities, configs, strict=True):
                evaluate_patient_facility_default_values(patient, facility)
                self.assertEqual(PatientIdentifier.objects.get(patient=patient, config=config).value, "20270000001")
