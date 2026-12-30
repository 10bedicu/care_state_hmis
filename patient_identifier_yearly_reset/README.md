# Patient Identifier Yearly Reset Plugin

Restarts auto-generated UHIDs from 1 every year, starting in 2027.

## What It Does

- Keeps a count for each patient identifier config, in that config's `meta`. The first patient of the year resets it, at midnight in the server timezone (`Asia/Kolkata` in CARE), and every patient after that gets the next number.
- Puts the number into the config's own format in place of `patient_count`. For example, `f'{current_year_yyyy}{patient_count:07d}'` gives `20270000001`. A starting number in the format, such as `15000 + patient_count`, is kept.
- Leaves formats without the year alone, because restarting them would repeat old numbers.
- Keeps UHIDs typed by staff, and skips numbers that are already in use.

## Setup

There are no settings or migrations. Add the plug to both the web and Celery environments before the year starts. Without the plug, CARE numbers UHIDs from its own total count, which would mix two series in one year.

To drop a starting number from the format, change it after midnight on 1 January with the plug live. Dropping it earlier repeats numbers from the old year. Changing the format does not change the count.
