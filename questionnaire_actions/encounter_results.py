"""Returns the results of "Encounters" action configurations to the browser.

CARE runs the "Encounters" configurations when an encounter is created (in
its generic create step), but drops what they report. Actions that work in
the browser, such as "Redirect", need those results in the create response,
the way CARE returns them for questionnaire submits and appointment
bookings.

At start-up this wraps two methods of CARE's ``EncounterViewSet``:

- ``perform_actions``: keeps the results of the run.
- ``handle_create``: adds them to the create response as ``_actions``.

Nothing else changes: the configurations run where and when CARE runs them.
This relies on CARE internals; if ``EncounterViewSet`` does not run actions
(no ``perform_actions``), a warning is logged and nothing is wrapped. The
plug's tests check the wrapping on every CARE upgrade.
"""

import logging

logger = logging.getLogger(__name__)

_RESULTS = "_questionnaire_actions_results"
_INSTALLED = "_questionnaire_actions_returns_results"


def install_encounter_results():
    from care.emr.api.viewsets.encounter import EncounterViewSet

    if getattr(EncounterViewSet, _INSTALLED, False):
        return
    if not callable(getattr(EncounterViewSet, "perform_actions", None)):
        logger.warning(
            "questionnaire_actions: CARE's EncounterViewSet does not run actions; "
            '"Encounters" configurations cannot redirect after an encounter is created.'
        )
        return

    perform_actions = EncounterViewSet.perform_actions
    handle_create = EncounterViewSet.handle_create

    def perform_actions_keeping_results(self, instance):
        results = perform_actions(self, instance)
        kept = getattr(self, _RESULTS, None)
        if kept is not None:
            kept.extend(results or [])
        return results

    def handle_create_returning_results(self, request_data):
        setattr(self, _RESULTS, [])
        try:
            data = handle_create(self, request_data)
            if isinstance(data, dict):
                data["_actions"] = getattr(self, _RESULTS)
            return data
        finally:
            setattr(self, _RESULTS, None)

    EncounterViewSet.perform_actions = perform_actions_keeping_results
    EncounterViewSet.handle_create = handle_create_returning_results
    setattr(EncounterViewSet, _INSTALLED, True)
