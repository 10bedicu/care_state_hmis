from django.apps import AppConfig

PLUGIN_NAME = "patient_identifier_yearly_reset"


class PatientIdentifierYearlyResetConfig(AppConfig):
    name = PLUGIN_NAME

    def ready(self):
        from care.emr.resources.patient_identifier import default_expression_evaluator
        from patient_identifier_yearly_reset.uhid import yearly_uhid

        default_expression_evaluator.evaluate_patient_default_expression = yearly_uhid
