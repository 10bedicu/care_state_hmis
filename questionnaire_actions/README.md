# questionnaire_actions

Adds **questionnaire actions** to Questionnaire Studio's "Then" list, without
changing CARE. Each action is one module in `questionnaire_actions/instructions/`;
adding one later means adding a module and a line to a list.

Actions whose effect happens in the browser also need a handler in the
frontend plug, [`care_govt_hmis_fe`](https://github.com/egovhealthcare/care_govt_hmis_fe)
(`src/lib/questionnaireActions/`).

## Actions included

| Action | Slug | Type | Offered for | Needs the frontend? |
| --- | --- | --- | --- | --- |
| [Redirect to questionnaire](#redirect-to-questionnaire) | `redirect_to_questionnaire` | `REDIRECT` | Encounter questionnaires, and "Encounters" action configurations | Yes (opens the questionnaire) |
| [Redirect to path](#redirect-to-path) | `redirect_to_path` | `REDIRECT` | Encounter questionnaires, and "Encounters" action configurations | Yes (opens the path) |

When several actions of one submission redirect, only the first one that ran
takes effect.

## How it plugs into CARE

CARE's action registry lives in code, not in the database: every instruction is
a Python class (`BaseInstruction`) added to an in-memory registry at start-up.
This plug's `AppConfig.ready()` registers every class listed in `INSTRUCTIONS`
(`questionnaire_actions/instructions/__init__.py`). Studio reads the registry
over the API, so a registered instruction shows up under "Then" with a form
built from its input schema.

On every submission CARE runs the form's actions and returns what each
instruction reported in the response's `_actions`:

```json
{ "slug": "<instruction slug>", "instruction_type": "NOTIFY", "results": { … } }
```

CARE's frontend shows any `results.message` as a toast. Anything else is up to
the frontend plug.

## Enable

Add the plug to CARE's plug configuration, like the other plugs in this
repository:

```python
Plug(
    name="questionnaire_actions",
    package_name="git+https://github.com/10bedicu/care_state_hmis.git",
    version="@main",
    configs={},
)
```

It has no settings, models or migrations. Restart the backend after enabling it.

## Adding an action

1. **Write the instruction** in a new module, for example
   `questionnaire_actions/instructions/my_action.py`:

   ```python
   from pydantic import BaseModel, Field

   from care.action_evaluator.context_engine.contexts.core import (
       EncounterQuestionnaireContext,
   )
   from care.action_evaluator.instruction_engine.base import (
       BaseInstruction,
       InstructionType,
   )


   class MyActionInput(BaseModel):
       note: str = Field(title="Note", description="Shown to the author in Studio.")


   class MyActionOutput(BaseModel):
       message: str | None = None


   class MyActionInstruction(BaseInstruction):
       slug = "my_action"                      # unique across CARE and all plugs
       context = EncounterQuestionnaireContext  # which questionnaires offer it
       instruction_type = InstructionType.NOTIFY
       input_schema = MyActionInput            # becomes the form in Studio
       output_schema = MyActionOutput

       def evaluate(self) -> dict:
           # Runs on submit. self.context, self.inputs and self.user are set.
           return {"message": f"Noted: {self.inputs['note']}"}

       @classmethod
       def authorize(cls, request, user, params: dict) -> bool:
           # Runs when the questionnaire is saved. Raise a DRF ValidationError
           # to refuse bad params; the author sees it in Studio.
           return True
   ```

2. **List it** in `INSTRUCTIONS` in `questionnaire_actions/instructions/__init__.py`.
3. **Test it** in `questionnaire_actions/tests/` (see `test_redirect_to_path.py`).
   `test_registration.py` already checks that every listed action registers and
   renders for Studio.
4. **Decide whether the browser must do something**, using the instruction type:

   | Effect | Example | Frontend handler? |
   | --- | --- | --- |
   | Changes data on the server | tag the patient, set a priority | No: do it in `evaluate()` (`PERFORMED`) |
   | Shows a message | a reminder | No: return `{"message": …}`; CARE toasts it (`NOTIFY`) |
   | Happens in the browser | open a page, print, refresh a view | Yes: add a handler in `care_govt_hmis_fe` |

5. **Release** both plugs (the frontend only if you added a handler), then
   restart the backend.

Keep in mind:

- Studio builds the param form from the input schema: text (with an **(x)**
  button to insert answers), number, true/false, a dropdown (an Enum), and
  JSON. A dropdown's choices can come from the database: add an `enum` to the
  param in each response of the instruction list, as `studio.py` does for
  "Redirect to questionnaire". Don't add it in `render_dict()`: CARE caches
  that output once and shows it to every user. Studio labels each choice by
  humanizing its value (`basic-checkup` shows as "Basic checkup"), so use
  readable values such as slugs.
- Studio shows every param of an instruction at once. Rather than params that
  only apply to some choices, write one instruction per kind of action, as
  the two redirects do.
- Studio reads `{name}` in a text param as a reference to an answer and saves
  the value as an expression. Do not use `{…}` for your own placeholders.
- A slug can be registered only once. If CARE or another plug already uses
  yours, the backend refuses to start and says which class holds it.
- Contexts available in CARE include `EncounterQuestionnaireContext` and
  `PatientQuestionnaireContext` (`care/action_evaluator/context_engine/contexts/`).

## Redirect to questionnaire

| | |
| --- | --- |
| Slug | `redirect_to_questionnaire` |
| Shown in Studio as | "Redirect to questionnaire" (badge: Redirect) |
| Type | `REDIRECT` |
| Offered for | Encounter questionnaires, and **Encounters** configurations on the admin Actions page (`EncounterContext`) |
| Module | `questionnaire_actions/instructions/redirect_to_questionnaire.py` |

Opens another questionnaire for the same patient, and encounter when there is
one, once the form is saved. The backend only resolves and checks the
questionnaire; the frontend plug owns the route it maps to.

**Input:** `questionnaire`, required, picked from a dropdown in Studio and
stored as the questionnaire's slug. A questionnaire id works too.

The dropdown lists the slugs of the active patient and encounter
questionnaires the person using Studio can read, by the same rule as CARE's
own questionnaire list; personal questionnaires are left out. Studio shows
each as its humanized slug, for example `basic-checkup` as "Basic checkup".
Stock Studio draws this from the schema's `enum`, so care_fe needs no change.

CARE caches the instruction list per process and shows that copy to every
user, so the choices are not in it. `studio.py` wraps CARE's instruction
list endpoint and adds the requesting user's choices to a copy of each
response. New questionnaires show up without a restart. If a CARE upgrade
renames that endpoint, a warning is logged and the param becomes a text
field where a slug or id can still be typed.

**When the questionnaire is saved**, `authorize()` refuses a questionnaire
that doesn't exist, that the author cannot read, or whose subject is not a
patient or encounter.

**When the form is submitted**, `evaluate()` finds the questionnaire. Slugs
are unique per scope, not globally, so the most specific one wins: the
submitter's own, the encounter's facility's, its organizations', then the
instance's. An id is followed to its latest revision. It must be active, of
the encounter's facility (or instance-wide), readable by the submitter, and
fillable by them; an encounter questionnaire also needs an encounter. It
reports:

```json
{
  "performed": true,
  "patient": "<id>", "encounter": "<id>", "facility": "<id>",
  "questionnaire": { "id": "<id>", "slug": "…", "title": "…", "subject_type": "encounter" }
}
```

The frontend plug opens:

| Questionnaire for | Route |
| --- | --- |
| an encounter | `/facility/<facility>/patient/<patient>/encounter/<encounter>/questionnaire/<questionnaire id>` |
| a patient | `/facility/<facility>/patient/<patient>/questionnaire/<questionnaire id>` (`/patient/<patient>/…` without a facility) |

## Redirect to path

| | |
| --- | --- |
| Slug | `redirect_to_path` |
| Shown in Studio as | "Redirect to path" (badge: Redirect) |
| Type | `REDIRECT` |
| Offered for | Encounter questionnaires, and **Encounters** configurations on the admin Actions page (`EncounterContext`) |
| Module | `questionnaire_actions/instructions/redirect_to_path.py` |

Opens a CARE page once the form is saved.

**Input:** `path`, required, plain text: a CARE path starting with `/`.
`:facilityId`, `:patientId` and `:encounterId` are filled in from the
encounter, and `:accountId` with the patient's open account: the newest
active, open account in the encounter's facility, the one CARE's own Account
button opens. Each must be a whole path segment or a whole query value
(`?patient_filter=:patientId`). Write them without `{ }`: Studio reads `{…}`
as a reference to an answer.

Some paths:

| Page | Path |
| --- | --- |
| Patient's accounts | `/facility/:facilityId/patient/:patientId/accounts` |
| Patient's open account | `/facility/:facilityId/billing/account/:accountId` |
| Patient's files | `/facility/:facilityId/patient/:patientId/files` |
| Encounter overview | `/facility/:facilityId/patient/:patientId/encounter/:encounterId/updates` |
| Encounter medicines | `/facility/:facilityId/patient/:patientId/encounter/:encounterId/medicines` |
| Discharge form | `/facility/:facilityId/patient/:patientId/encounter/:encounterId/questionnaire/encounter?toDischarge=true` |
| A report | `/facility/:facilityId/patient/:patientId/encounter/:encounterId/report/template/<template slug>` |

**When the questionnaire is saved**, `authorize()` refuses anything that isn't
a CARE path: web addresses, `//host`, `javascript:`, spaces, backslashes,
`{ }` and other placeholders. A value inserted from an answer with Studio's
**(x)** button is accepted on save and checked on submit.

**When the form is submitted**, `evaluate()` checks the path again and fills
in the ids. A path using `:facilityId`, `:encounterId` or `:accountId` needs
an encounter, and one using `:accountId` needs an open account; otherwise
nothing opens and a toast says why.
It reports:

```json
{ "performed": true, "path": "/facility/<id>/patient/<id>/accounts" }
```

The frontend plug opens the path as is, and only if it is a CARE path.

## Both redirects

When a redirect can't be used, `performed` is `false` and `message` says why;
CARE shows it as a toast and nothing opens. A successful redirect has no
`message`, so CARE shows no toast for it. When several redirects run for one
save, only the first one takes effect.

**Use them in Studio:** open an encounter questionnaire, go to **Actions**,
add an action, choose **Redirect to questionnaire** or **Redirect to path**
under **Then**, fill it in, and save.

### After an encounter is created

1. Open **Admin → Actions → New** and set **Runs for** to **Encounters**.
2. Under **Then**, choose **Redirect to path** with, for example,
   `/facility/:facilityId/patient/:patientId/accounts`, or **Redirect to
   questionnaire**.
3. Save.

This needs a CARE that has the `ENCOUNTER` action context and runs those
configurations when an encounter is created, and a care_fe that offers
**Encounters** under **Runs for**. CARE runs them but drops their results, so
this plug returns them (`encounter_results.py`): at start-up it wraps
`EncounterViewSet.perform_actions` to keep the results and
`EncounterViewSet.handle_create` to add them to the create response as
`_actions`. Reads and updates are untouched. On a CARE whose
`EncounterViewSet` does not run actions, the plug logs a warning and wraps
nothing. When upgrading CARE, run this plug's tests: they check the wrapping.

CARE doesn't run an instruction's save-time checks for action
configurations, so a destination that can't be used saves, and is reported
as a toast when the configuration runs, with nothing opened.

## Before you remove an action or disable the plug

When a form's action names an instruction CARE no longer has, CARE fails the
whole submission. Remove the action from every questionnaire that uses it
**before** deleting it from `INSTRUCTIONS` or disabling this plug. Do not rename
a released action's slug for the same reason.

## Tests

From a CARE checkout with the plug installed and enabled:

```bash
python manage.py test questionnaire_actions --settings=config.settings.test
```
