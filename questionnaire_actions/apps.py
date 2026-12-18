from django.apps import AppConfig

PLUGIN_NAME = "questionnaire_actions"


class QuestionnaireActionsConfig(AppConfig):
    name = PLUGIN_NAME

    def ready(self):
        from questionnaire_actions.instructions import register_instructions

        # CARE's action registry is an in-process dict filled at start-up.
        # Registering here adds this plug's actions to Questionnaire Studio's
        # "Then" list without changing CARE itself.
        register_instructions()
