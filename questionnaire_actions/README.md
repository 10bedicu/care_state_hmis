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
| [Redirect](#redirect) | `redirect` | `REDIRECT` | Encounter questionnaires | Yes (opens the destination) |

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
3. **Test it** in `questionnaire_actions/tests/` (see `test_redirect.py`).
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
  JSON. Hints in `json_schema_extra` ask for more: `x-care-picker`
  (`tag_config`, `questionnaire`, `report_template`) renders a picker that
  stores the record's id, and `x-care-show-when: {"<param>": <value>}` shows a
  param only while another param has that value. The `questionnaire` and
  `report_template` pickers and `x-care-show-when` need a care_fe with Studio
  support for them; without it the param is a plain text field.
- Studio reads `{name}` in a text param as a reference to an answer and saves
  the value as an expression. Do not use `{…}` for your own placeholders.
- A slug can be registered only once. If CARE or another plug already uses
  yours, the backend refuses to start and says which class holds it.
- Contexts available in CARE include `EncounterQuestionnaireContext` and
  `PatientQuestionnaireContext` (`care/action_evaluator/context_engine/contexts/`).

## Redirect

| | |
| --- | --- |
| Slug | `redirect` |
| Shown in Studio as | "Redirect" (badge: Redirect) |
| Type | `REDIRECT` |
| Offered for | Encounter questionnaires (`EncounterQuestionnaireContext`) |
| Module | `questionnaire_actions/instructions/redirect.py` |

Sends the submitter to another screen once the form is saved. The backend only
resolves and checks the destination; the frontend plug owns the route it maps
to.

**Inputs** (Studio shows only the ones for the chosen destination):

| Param | Shown when | What it is |
| --- | --- | --- |
| `destination` ("Go to") | always | `questionnaire`, `report`, `patient` or `encounter` |
| `questionnaire` | Go to = questionnaire | the questionnaire to open, picked in Studio (stored as its id) |
| `template` | Go to = report | the report template to open, picked in Studio (stored as its id) |
| `patient_page` | Go to = patient | `updates` (default), `demography`, `appointments`, `encounters`, `notes`, `files`, `accounts`, `clinical_history` |
| `encounter_page` | Go to = encounter | `updates` (default), `medicines`, `notes`, `files`, `service_requests` |

**When the questionnaire is saved**, `authorize()` refuses a missing
destination; a questionnaire that is missing, that the author cannot read, or
whose subject is not a patient or encounter; and a report template that is
missing or not a patient or encounter report.

**When the form is submitted**, `evaluate()` checks the destination again for
the submitter and this patient and encounter:

- **Questionnaire:** follows it to its latest revision; it must be active, of
  the encounter's facility (or instance-wide), readable by the submitter, and
  fillable by them (an encounter questionnaire also needs an encounter).
- **Report:** the template must be active, of a patient or encounter context,
  of the encounter's facility (or instance-wide), and the submitter must be
  allowed to generate reports there.
- **Encounter page:** needs an encounter.

It reports:

```json
{
  "performed": true,
  "destination": "questionnaire",
  "patient": "<id>", "encounter": "<id>", "facility": "<id>",
  "questionnaire": { "id": "<id>", "slug": "…", "title": "…", "subject_type": "encounter" },
  "template": null,
  "page": null,
  "message": "Opening “…”"
}
```

When the destination can't be used, `performed` is `false` and `message`
says why; CARE shows it as a toast and nothing opens. CARE also toasts the
"Opening …" message of a successful redirect.

The frontend plug maps the result to a CARE route:

| Destination | Route |
| --- | --- |
| questionnaire (encounter) | `/facility/<facility>/patient/<patient>/encounter/<encounter>/questionnaire/<questionnaire id>` |
| questionnaire (patient) | `/facility/<facility>/patient/<patient>/questionnaire/<questionnaire id>` (`/patient/<patient>/…` without a facility) |
| report (encounter) | `/facility/<facility>/patient/<patient>/encounter/<encounter>/report/template/<template slug>` |
| report (patient) | `/facility/<facility>/patient/<patient>/report/template/<template slug>` |
| patient | `/facility/<facility>/patient/<patient>/<patient_page>` |
| encounter | `/facility/<facility>/patient/<patient>/encounter/<encounter>/<encounter_page>` |

**Use it in Studio:** open an encounter questionnaire, go to **Actions**, add
an action with a condition, choose **Redirect** under **Then**, pick where to
go, and save.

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
