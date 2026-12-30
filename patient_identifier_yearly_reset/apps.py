from django.apps import AppConfig

PLUGIN_NAME = "patient_identifier_yearly_reset"


class PatientIdentifierYearlyResetConfig(AppConfig):
    name = PLUGIN_NAME

    def ready(self):
        import patient_identifier_yearly_reset.signals  # noqa
