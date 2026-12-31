# Patient Identifier Yearly Reset Plugin

Restarts auto-generated UHIDs from 1 every year.

## What It Does

At midnight on 1 January, in the server timezone (`Asia/Kolkata` in CARE), a Celery job rewrites the format of every active patient identifier config named `UHID`. The new format has the year typed in and takes away the UHIDs issued so far:

| Before | After, with 320703 UHIDs issued |
| --- | --- |
| `f'{current_year_yyyy}{patient_count:07d}'` | `f'2027{patient_count - 320703 + 1:07d}'` |
| `f'{current_year_yy}{patient_count:07d}'` | `f'27{patient_count - 320703 + 1:07d}'` |

- The new format is always the year and a 7-digit count. Anything else in the old one, such as a starting number, is dropped.
- A config that already has a UHID for the new year is left alone, so a second or late run cannot repeat numbers.

## Setup

There are no settings or migrations. Add the plug to the Celery beat and worker environments before the year starts.

If Celery was down at midnight, run the job from the Django shell. In the first year, do it before 05:30 IST, when CARE's own year changes. In later years the format still has the old year typed in, so patients keep getting that year's numbers until the job runs.

```python
from patient_identifier_yearly_reset.tasks import restart_uhid_count
restart_uhid_count()
```
