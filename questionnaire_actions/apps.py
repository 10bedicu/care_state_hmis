from django.apps import AppConfig

PLUGIN_NAME = "questionnaire_actions"


class QuestionnaireActionsConfig(AppConfig):
    name = PLUGIN_NAME

    def ready(self):
        from questionnaire_actions.encounter_results import install_encounter_results
        from questionnaire_actions.instructions import register_instructions
        from questionnaire_actions.studio import install_questionnaire_dropdown

        # CARE's action registry is an in-process dict filled at start-up.
        # Registering here adds this plug's actions to Questionnaire Studio's
        # "Then" list without changing CARE itself.
        register_instructions()
        # CARE runs "Encounters" configurations on create but drops their
        # results; return them, so a redirect reaches the browser.
        install_encounter_results()
        # "Redirect to questionnaire" is a dropdown of the questionnaires the
        # person using Studio can read.
        install_questionnaire_dropdown()
