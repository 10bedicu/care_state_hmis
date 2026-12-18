"""Adds the questionnaire dropdown to Studio's instruction list, per user.

"Redirect to questionnaire" is a dropdown in Studio because its param gets
an ``enum`` of questionnaire slugs. Those choices must be only the
questionnaires the person asking can read, the same ones CARE's own
questionnaire list shows them.

CARE renders the instruction list once per process and shares that cached
copy with every user, so the choices cannot go in it. Instead, this wraps
the ``instructions`` endpoint of CARE's ``ActionConfigurationViewSet``: it
lets CARE build its response, then adds the requesting user's choices to a
copy. CARE's cached list is never changed.

This relies on a CARE internal. If CARE renames the endpoint, nothing is
wrapped, a warning is logged, and the param shows as a plain text field in
which a slug or id can still be typed.
"""

import copy
import functools
import logging

from rest_framework.response import Response

logger = logging.getLogger(__name__)

_INSTALLED = "_questionnaire_actions_adds_dropdown"


def add_questionnaire_choices(instructions, user):
    """`instructions` (CARE's rendered list) with the "Redirect to
    questionnaire" param turned into a dropdown of what `user` can read."""
    from questionnaire_actions.instructions.redirect_to_questionnaire import (
        RedirectToQuestionnaireInstruction,
        questionnaire_choices,
    )

    instructions = copy.deepcopy(instructions)
    for rendered in instructions:
        if rendered.get("slug") != RedirectToQuestionnaireInstruction.slug:
            continue
        # With nothing to choose from, it stays a text field.
        if choices := questionnaire_choices(user):
            param = rendered["input_schema"]["properties"]["questionnaire"]
            param["enum"] = choices
    return instructions


def install_questionnaire_dropdown():
    from care.emr.api.viewsets.action import ActionConfigurationViewSet

    if getattr(ActionConfigurationViewSet, _INSTALLED, False):
        return
    instructions = getattr(ActionConfigurationViewSet, "instructions", None)
    if not callable(instructions):
        logger.warning(
            "questionnaire_actions: CARE's instruction list endpoint was not "
            'found; "Redirect to questionnaire" shows a text field in Studio'
        )
        return

    # `wraps` keeps the @action settings, so CARE's router still serves it.
    @functools.wraps(instructions)
    def instructions_with_questionnaires(self, request, *args, **kwargs):
        response = instructions(self, request, *args, **kwargs)
        listed = getattr(response, "data", None)
        if not isinstance(listed, dict) or not isinstance(
            listed.get("instructions"), list
        ):
            return response
        return Response(
            {
                **listed,
                "instructions": add_questionnaire_choices(
                    listed["instructions"], request.user
                ),
            }
        )

    ActionConfigurationViewSet.instructions = instructions_with_questionnaires
    setattr(ActionConfigurationViewSet, _INSTALLED, True)
