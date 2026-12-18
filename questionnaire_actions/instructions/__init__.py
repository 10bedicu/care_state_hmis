"""The questionnaire action instructions this plug adds to CARE.

Questionnaire Studio lists every instruction in CARE's action registry under
"Then". CARE fills that registry in-process at start-up, so a plug can add
instructions without changing CARE: list them here and ``apps.ready()``
registers each one.

To add an action, write a ``BaseInstruction`` subclass in a module of this
package and append it to ``INSTRUCTIONS``. If it needs something done in the
browser, also add a handler for its slug to the ``care_govt_hmis_fe`` plug.
See the README.
"""

from questionnaire_actions.instructions.redirect_to_path import (
    RedirectToPathInstruction,
)
from questionnaire_actions.instructions.redirect_to_questionnaire import (
    RedirectToQuestionnaireInstruction,
)

INSTRUCTIONS = [
    RedirectToQuestionnaireInstruction,
    RedirectToPathInstruction,
]


def register_instructions():
    """Add every instruction in ``INSTRUCTIONS`` to CARE's registry.

    ``ready()`` can run more than once (tests, some management commands) and
    the registry rejects a second registration of a slug, so an instruction
    already there is left alone. A slug that CARE or another plug already
    uses for a *different* class is an error: two actions cannot share one.
    """
    from care.emr.registries.actions.instruction import ActionInstructionRegistry

    for instruction in INSTRUCTIONS:
        existing = ActionInstructionRegistry.get_instruction(instruction.slug)
        if existing is instruction:
            continue
        if existing is not None:
            msg = f"Questionnaire action '{instruction.slug}' is already registered by {existing.__module__}.{existing.__qualname__}"
            raise RuntimeError(msg)
        ActionInstructionRegistry.register(instruction)
