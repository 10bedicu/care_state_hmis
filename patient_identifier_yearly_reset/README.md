# Patient Identifier Yearly Reset Plugin

Restarts auto-generated UHIDs from 1 every year, starting in 2027.

## What It Does

- Replaces the CARE function that generates patient identifiers (`evaluate_patient_default_expression`).
- Keeps a count for each patient identifier config, in that config's `meta`. The count restarts with the first patient registered after midnight on 1 January, in the server timezone (`Asia/Kolkata` in CARE).
- Puts the number into the config's own format in place of `patient_count`. For example, `f'{current_year_yyyy}{patient_count:07d}'` gives `20270000001`. A starting number in the format, such as `15000 + patient_count`, is kept.
- Leaves formats without the year alone, because restarting them would repeat old numbers.
- Skips numbers that are already in use.

## Setup

There are no settings or migrations. Add the plug to both the web and Celery environments before the year starts. Celery needs it because ABDM scan and share creates patients there. Without the plug, CARE numbers UHIDs from its own total count, which would mix two series in one year.

To drop a starting number from the format, change it soon after midnight on 1 January with the plug live. Dropping it earlier repeats numbers from the old year. Used numbers are skipped one at a time, so changing it, or adding the plug, months later can make one registration slow.
